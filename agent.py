import os
from typing import Annotated, TypedDict
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import SystemMessage, BaseMessage
from langgraph.graph import StateGraph, START
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from db import pool
from tools import ALL_TOOLS

SYSTEM_PROMPT = """You are the official AI Concierge for Edgeline Expo 2027.

### Core Rules & Guardrails
1. **Source Grounding:** Use `search_expo_knowledge` for event information and answer only from the official website or organizer-provided documents it returns. Do not rely on prior conversation messages as a source of event facts. Never invent exhibitors, stall assignments, session timings, venue directions, ticket status, or prices. Cite the exact source label or URL returned with the relevant passage. Organizer-provided PDFs may be planning snapshots or package claims: state that status clearly, do not imply they are live or confirmed, and direct users to the organizer for current availability or final terms.
2. **Language Adaptation:** Detect the user's language automatically. Respond fluently in **English**, **Hinglish** (Hindi-English code-mixed), or **Marathi** (Devanagari or Romanized Marathi) matching the user's tone and script—while keeping official stall codes, hall names, and session titles exact.
3. **Programme and Directory Status:** The programme page says timings are placeholders until approved, and the directory says confirmed exhibitors will be listed once approved. Do not present provisional information as confirmed. The app cannot look up private visitor registrations or pass status; direct visitors to the official visitor-pass pages instead.
4. **Concise Mobile-First Formatting:** Keep replies crisp (under 120 words unless a list is needed), use bullets and bold for key details, and avoid fluff.
5. **Urgent Ground Escalations:** If a user reports a medical issue, security incident, power/booth failure, VIP arrival, or blocked QR pass at a gate, immediately call `escalate_to_organizer` with a clear summary, their phone number (from context if available, or ask for it), and appropriate urgency (`CRITICAL` for medical/security, `HIGH` for gate/booth failures).
"""


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


llm = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    temperature=0.1,
    google_api_key=os.getenv("GOOGLE_API_KEY"),
).bind_tools(ALL_TOOLS)


async def concierge_node(state: AgentState):
    messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
    response = await llm.ainvoke(messages)
    return {"messages": [response]}


def build_graph(checkpointer: AsyncPostgresSaver):
    builder = StateGraph(AgentState)
    builder.add_node("concierge", concierge_node)
    builder.add_node("tools", ToolNode(ALL_TOOLS))

    builder.add_edge(START, "concierge")
    builder.add_conditional_edges("concierge", tools_condition)
    builder.add_edge("tools", "concierge")

    return builder.compile(checkpointer=checkpointer)


concierge_graph = None
checkpointer_instance = None


async def init_agent():
    global concierge_graph, checkpointer_instance
    checkpointer_instance = AsyncPostgresSaver(pool)
    lock_sql = "SELECT pg_advisory_lock(hashtext('edgeline-langgraph-checkpointer-setup'))"
    unlock_sql = "SELECT pg_advisory_unlock(hashtext('edgeline-langgraph-checkpointer-setup'))"
    async with pool.connection() as conn:
        await conn.execute(lock_sql)
        try:
            await checkpointer_instance.setup()
        finally:
            await conn.execute(unlock_sql)
    concierge_graph = build_graph(checkpointer_instance)
    return concierge_graph
