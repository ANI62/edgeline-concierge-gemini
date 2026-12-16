import asyncio
import logging
import os

import httpx
from langchain_core.tools import tool
from langchain_google_genai import GoogleGenerativeAIEmbeddings

from db import pool

logger = logging.getLogger("edgeline-tools")
OPS_WEBHOOK_URL = os.getenv("OPS_ALERT_WEBHOOK_URL", "")
EMBEDDING_MODEL = "models/gemini-embedding-001"
EMBEDDING_DIMENSIONS = 768

embedder = GoogleGenerativeAIEmbeddings(
    model=EMBEDDING_MODEL,
    google_api_key=os.getenv("GOOGLE_API_KEY"),
)


async def _embed_query(text: str) -> list[float]:
    return await asyncio.to_thread(
        embedder.embed_query,
        text,
        output_dimensionality=EMBEDDING_DIMENSIONS,
    )


@tool
async def search_expo_knowledge(query: str) -> str:
    """Search official Edgeline Expo pages and organizer-provided event documents."""
    embedding = await _embed_query(query)

    sql = """
        WITH vector_search AS (
            SELECT chunk_id, chunk_text, topic_category,
                   COALESCE(metadata ->> 'source_ref', metadata ->> 'source_url') AS source_ref,
                   ROW_NUMBER() OVER (ORDER BY distance) AS vec_rank
            FROM (
                SELECT chunk_id, chunk_text, topic_category, metadata,
                       embedding <=> %s::vector AS distance
                FROM faqs_embeddings
                ORDER BY distance
                LIMIT 15
            ) candidates
        ),
        keyword_search AS (
            SELECT chunk_id, chunk_text, topic_category, source_ref,
                   ROW_NUMBER() OVER (ORDER BY keyword_rank DESC) AS fts_rank
            FROM (
                SELECT chunk_id, chunk_text, topic_category,
                       COALESCE(metadata ->> 'source_ref', metadata ->> 'source_url') AS source_ref,
                       ts_rank_cd(fts_tokens, plainto_tsquery('english', %s)) AS keyword_rank
                FROM faqs_embeddings
                WHERE fts_tokens @@ plainto_tsquery('english', %s)
                ORDER BY keyword_rank DESC
                LIMIT 15
            ) candidates
        )
        SELECT
            COALESCE(v.topic_category, k.topic_category) AS topic,
            COALESCE(v.chunk_text, k.chunk_text) AS content,
            COALESCE(v.source_ref, k.source_ref) AS source_ref,
            (COALESCE(1.0 / (60 + v.vec_rank), 0.0) + COALESCE(1.0 / (60 + k.fts_rank), 0.0)) AS rrf_score
        FROM vector_search v
        FULL OUTER JOIN keyword_search k ON v.chunk_id = k.chunk_id
        ORDER BY rrf_score DESC
        LIMIT 4;
    """
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(sql, (embedding, query, query))
            rows = await cur.fetchall()

    if not rows:
        return (
            "No matching information was found in the indexed Edgeline Expo knowledge base. "
            "Check https://edgelineexpo.com/ or confirm with the event organizers."
        )

    return "\n\n---\n\n".join(
        f"[{topic}] Source: {source_ref}\n{content}"
        for topic, content, source_ref, _ in rows
    )


@tool
async def escalate_to_organizer(issue_summary: str, user_phone: str, urgency: str) -> str:
    """
    Logs high-priority ground issues and fires an instant webhook alert when configured.
    urgency MUST be one of: LOW, MEDIUM, HIGH, CRITICAL.
    """
    norm_urgency = urgency.strip().upper()
    if norm_urgency not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        norm_urgency = "HIGH"

    sql = """
        INSERT INTO chat_analytics_logs (
            session_id, channel, user_identifier, detected_language,
            user_query, bot_response, tools_invoked, intent_category,
            latency_ms, is_escalated, escalation_urgency, escalation_status, escalation_notes
        )
        VALUES (%s, 'whatsapp', %s, 'auto', %s, 'Escalated to ground ops',
                ARRAY['escalate_to_organizer'], 'escalation', 0, TRUE, %s, 'OPEN', %s)
        RETURNING log_id;
    """
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                sql,
                (f"esc_{user_phone}", user_phone, issue_summary, norm_urgency, issue_summary),
            )
            ticket_id = (await cur.fetchone())[0]
        await conn.commit()

    if OPS_WEBHOOK_URL:
        payload = {
            "text": (
                f"🚨 *EDGELINE 2027 OPS ESCALATION #{ticket_id}* [{norm_urgency}]\n"
                f"*Contact:* `{user_phone}`\n"
                f"*Issue:* {issue_summary}\n"
                f"*Venue:* PIECC Moshi, Pune"
            )
        }
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(OPS_WEBHOOK_URL, json=payload)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.error(f"Failed to post ops webhook for Ticket #{ticket_id}: {exc}")
            return (
                f"Escalation Ticket #{ticket_id} was logged, but the operations alert could not be delivered. "
                "Please contact the event organizer directly."
            )
        return f"Escalation Ticket #{ticket_id} logged and sent to the configured operations webhook."

    logger.warning("Escalation Ticket #%s logged without an operations webhook configured.", ticket_id)
    return (
        f"Escalation Ticket #{ticket_id} was logged, but no operations webhook is configured. "
        "Please contact the event organizer directly."
    )


ALL_TOOLS = [search_expo_knowledge, escalate_to_organizer]
