import json
import os
import time
import logging
import hmac
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import httpx
import redis.asyncio as redis
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage
from dotenv import load_dotenv

from db import pool
import agent as agent_module
from whatsapp_security import is_valid_meta_signature

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("edgeline-api")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
WHATSAPP_GRAPH_API_VERSION = os.getenv("WHATSAPP_GRAPH_API_VERSION", "v27.0")

redis_client = redis.from_url(REDIS_URL, decode_responses=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await pool.open()
    await agent_module.init_agent()
    logger.info("PostgreSQL pool and LangGraph Gemini Concierge Agent initialized.")
    yield
    await pool.close()
    await redis_client.aclose()


app = FastAPI(
    title="Edgeline 2027 Omnichannel Concierge API",
    version="1.0.0",
    lifespan=lifespan,
)

FRONTEND_DIR = Path(__file__).parent / "frontend"
app.mount(
    "/assets",
    StaticFiles(directory=FRONTEND_DIR / "assets"),
    name="frontend-assets",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/", include_in_schema=False)
async def frontend():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
async def health_check():
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT 1;")
    await redis_client.ping()
    return {
        "status": "healthy",
        "event": "Edgeline 2027",
        "integrations": {
            "whatsapp_webhook": bool(WHATSAPP_VERIFY_TOKEN and WHATSAPP_APP_SECRET),
            "whatsapp_sending": bool(WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID),
        },
    }


async def check_rate_limit(identifier: str, limit: int = 20, window_sec: int = 60) -> bool:
    key = f"rl:{identifier}"
    count = await redis_client.incr(key)
    if count == 1:
        await redis_client.expire(key, window_sec)
    return count <= limit


def _classify_intent(tools_used: list[str]) -> str:
    if "escalate_to_organizer" in tools_used:
        return "escalation"
    if "search_expo_knowledge" in tools_used:
        return "official_site_search"
    return "general_greeting"


def _extract_text_content(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [block.get("text", "") for block in content if isinstance(block, dict)]
        return "".join(parts)
    return str(content)


async def log_chat_interaction(
    session_id: str,
    channel: str,
    user_identifier: str,
    user_query: str,
    bot_response: str,
    tools_invoked: list[str],
    latency_ms: int,
):
    intent = _classify_intent(tools_invoked)
    is_escalated = "escalate_to_organizer" in tools_invoked
    sql = """
        INSERT INTO chat_analytics_logs (
            session_id, channel, user_identifier, user_query, bot_response,
            tools_invoked, intent_category, latency_ms, is_escalated,
            escalation_urgency, escalation_status
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
    """
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                sql,
                (
                    session_id,
                    channel,
                    user_identifier,
                    user_query,
                    bot_response,
                    tools_invoked,
                    intent,
                    latency_ms,
                    is_escalated,
                    "HIGH" if is_escalated else None,
                    "OPEN" if is_escalated else "N/A",
                ),
            )
        await conn.commit()


async def run_concierge_turn(
    thread_id: str,
    channel: str,
    user_identifier: str,
    user_text: str,
) -> str:
    start_time = time.perf_counter()

    contextual_input = f"[Channel: {channel} | User ID: {user_identifier}]\n{user_text}"
    config = {"configurable": {"thread_id": thread_id}}

    result = await agent_module.concierge_graph.ainvoke(
        {"messages": [HumanMessage(content=contextual_input)]},
        config=config,
    )

    messages = result["messages"]
    final_reply = ""
    tools_invoked: list[str] = []

    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            break
        if isinstance(msg, ToolMessage) and msg.name:
            tools_invoked.append(msg.name)
        elif isinstance(msg, AIMessage) and msg.content and not final_reply:
            final_reply = _extract_text_content(msg.content)

    latency_ms = int((time.perf_counter() - start_time) * 1000)
    await log_chat_interaction(
        session_id=thread_id,
        channel=channel,
        user_identifier=user_identifier,
        user_query=user_text,
        bot_response=final_reply,
        tools_invoked=list(set(tools_invoked)),
        latency_ms=latency_ms,
    )
    return final_reply


class WebChatRequest(BaseModel):
    session_id: str = Field(..., min_length=4, max_length=100)
    message: str = Field(..., min_length=1, max_length=1500)
    user_phone: Optional[str] = None


class WebChatResponse(BaseModel):
    session_id: str
    reply: str


@app.post("/chat/web", response_model=WebChatResponse)
async def web_chat_endpoint(payload: WebChatRequest, request: Request):
    client_ip = request.client.host if request.client else payload.session_id
    if not await check_rate_limit(f"web:{client_ip}", limit=25, window_sec=60):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a moment.")

    thread_id = f"web:{payload.session_id}"
    user_id = payload.user_phone or payload.session_id
    reply = await run_concierge_turn(
        thread_id=thread_id,
        channel="web",
        user_identifier=user_id,
        user_text=payload.message,
    )
    return WebChatResponse(session_id=payload.session_id, reply=reply)


async def send_whatsapp_message(to_phone: str, text_body: str):
    if not WHATSAPP_ACCESS_TOKEN and not WHATSAPP_PHONE_NUMBER_ID:
        logger.info("WhatsApp credentials are not configured; outbound message skipped.")
        return

    if not WHATSAPP_ACCESS_TOKEN or not WHATSAPP_PHONE_NUMBER_ID:
        raise RuntimeError("Both WhatsApp access token and phone number ID must be configured.")

    url = (
        f"https://graph.facebook.com/{WHATSAPP_GRAPH_API_VERSION}/"
        f"{WHATSAPP_PHONE_NUMBER_ID}/messages"
    )
    headers = {
        "Authorization": f"Bearer {WHATSAPP_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"body": text_body[:4096]},
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.is_error:
            logger.error("WhatsApp Cloud API returned HTTP %s.", resp.status_code)
            resp.raise_for_status()


async def process_whatsapp_event(wamid: str, from_phone: str, text_body: str):
    dedup_key = f"wamid:{wamid}"
    if not await redis_client.set(dedup_key, "1", ex=86400, nx=True):
        return

    if not await check_rate_limit(f"wa:{from_phone}", limit=20, window_sec=60):
        await send_whatsapp_message(
            from_phone,
            "You are sending messages too quickly. Please wait 30 seconds before your next query.",
        )
        return

    thread_id = f"wa:{from_phone}"
    reply = await run_concierge_turn(
        thread_id=thread_id,
        channel="whatsapp",
        user_identifier=from_phone,
        user_text=text_body,
    )
    await send_whatsapp_message(from_phone, reply)


@app.get("/webhook/whatsapp")
async def verify_whatsapp_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    if not WHATSAPP_VERIFY_TOKEN:
        raise HTTPException(status_code=503, detail="WhatsApp webhook verification is not configured.")
    if (
        hub_mode == "subscribe"
        and hub_verify_token
        and hmac.compare_digest(hub_verify_token, WHATSAPP_VERIFY_TOKEN)
    ):
        if hub_challenge is None:
            raise HTTPException(status_code=400, detail="Missing webhook challenge.")
        return PlainTextResponse(hub_challenge)
    raise HTTPException(status_code=403, detail="Invalid WhatsApp verify token")


@app.post("/webhook/whatsapp")
async def receive_whatsapp_webhook(request: Request, background_tasks: BackgroundTasks):
    if not WHATSAPP_APP_SECRET:
        raise HTTPException(status_code=503, detail="WhatsApp webhook signature verification is not configured.")

    raw_body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    if not is_valid_meta_signature(raw_body, signature, WHATSAPP_APP_SECRET):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")

    try:
        body = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON webhook payload.") from exc

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Webhook payload must be a JSON object.")
    if body.get("object") != "whatsapp_business_account":
        return {"status": "ignored"}

    entries = body.get("entry", [])
    if not isinstance(entries, list):
        raise HTTPException(status_code=400, detail="Webhook entry must be a list.")

    for entry in entries:
        if not isinstance(entry, dict):
            raise HTTPException(status_code=400, detail="Webhook entry must be an object.")
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            raise HTTPException(status_code=400, detail="Webhook changes must be a list.")
        for change in changes:
            if not isinstance(change, dict):
                raise HTTPException(status_code=400, detail="Webhook change must be an object.")
            value = change.get("value", {})
            if not isinstance(value, dict):
                raise HTTPException(status_code=400, detail="Webhook value must be an object.")
            messages = value.get("messages", [])
            if not isinstance(messages, list):
                raise HTTPException(status_code=400, detail="Webhook messages must be a list.")
            for message in messages:
                if not isinstance(message, dict):
                    raise HTTPException(status_code=400, detail="Webhook message must be an object.")
                if message.get("type") != "text":
                    continue
                text = message.get("text")
                if (
                    not isinstance(message.get("id"), str)
                    or not isinstance(message.get("from"), str)
                    or not isinstance(text, dict)
                    or not isinstance(text.get("body"), str)
                ):
                    raise HTTPException(status_code=400, detail="Malformed incoming text message.")
                background_tasks.add_task(
                    process_whatsapp_event,
                    message["id"],
                    message["from"],
                    text["body"],
                )

    return {"status": "received"}
