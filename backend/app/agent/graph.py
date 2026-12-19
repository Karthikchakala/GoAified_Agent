"""Explicit LangGraph StateGraph for the Deskline HR & IT Helpdesk Agent.

Graph topology (Defense in Depth):
    input_guardrail -> (if blocked: refusal_node -> END)
                    -> agent_router <-> tool_node (RAG + MCP)
                    -> output_guardrail -> END
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any, Literal, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, StateGraph

from app.agent.prompts import AGENT_SYSTEM_PROMPT, build_refusal_message
from app.agent.state import AgentState
from app.agent.tools import (
    AGENT_TOOLS,
    MCP_TOOL_NAMES,
    RAG_TOOL_NAMES,
    TOOLS_BY_NAME,
)
from app.config import get_settings
from app.guardrails.input_guard import run_input_guardrail
from app.guardrails.output_guard import run_output_guardrail
from app.providers.llm_provider import (
    MissingAPIKeyError,
    ainvoke_llm_with_retry,
    get_llm,
)
from app.schemas import AgentResponse, ChatHistoryItem, SourceCitation

logger = logging.getLogger("deskline.agent.graph")


def _extract_text_content(content: Any) -> str:
    """Safely normalize string or multimodal list-of-blocks LLM responses to text."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "\n".join(parts).strip()
    return str(content or "").strip()


async def input_guardrail_node(state: AgentState) -> dict[str, Any]:
    """Node 1: Three-layer input guardrail (regex -> Presidio PII redaction -> LLM classifier)."""
    user_text = state.get("user_input", "")
    has_prior = bool(state.get("has_prior_context", False))

    result = await run_input_guardrail(user_text, has_prior_hr_it_context=has_prior)
    return {
        "sanitized_input": result.sanitized_text,
        "guardrail_status": result.status,
        "guardrail_reason": result.reason,
        "pii_redacted": result.pii_redacted,
        "pii_types_detected": list(result.pii_types_detected),
        "missing_key": result.missing_key,
        "messages": [HumanMessage(content=result.sanitized_text)],
    }


def route_after_input_guardrail(
    state: AgentState,
) -> Literal["refusal_node", "agent_router"]:
    """Conditional edge: block unsafe or off-topic inputs immediately."""
    status = state.get("guardrail_status", "passed")
    if status in ("blocked_injection", "blocked_off_topic"):
        return "refusal_node"
    return "agent_router"


async def refusal_node(state: AgentState) -> dict[str, Any]:
    """Node 2 (blocked branch): Return crisp safe refusal with zero main-agent LLM calls."""
    status = state.get("guardrail_status", "blocked_off_topic")
    reason = state.get("guardrail_reason", "")
    return {
        "final_answer": build_refusal_message(status, reason),
        "sources": [],
    }


async def agent_router_node(state: AgentState) -> dict[str, Any]:
    """Node 3: Invoke the swappable chat model bound to RAG + MCP tools."""
    cfg = get_settings()

    if state.get("missing_key"):
        key_name = state["missing_key"]
        return {
            "messages": [
                AIMessage(
                    content=(
                        f"Deskline isn't connected to an LLM key yet (`{key_name}` is missing or "
                        "still a placeholder in `.env`). Add your key to `.env` and restart the "
                        "app container to start chatting."
                    )
                )
            ],
            "iterations": state.get("iterations", 0) + 1,
        }

    try:
        llm = get_llm(settings=cfg)
        llm_with_tools = llm.bind_tools(AGENT_TOOLS)
    except MissingAPIKeyError as exc:
        return {
            "missing_key": exc.env_var,
            "messages": [
                AIMessage(
                    content=(
                        f"Deskline isn't connected to an LLM key yet (`{exc.env_var}` is missing "
                        "or still a placeholder in `.env`). Add your key to `.env` and restart "
                        "the app container to start chatting."
                    )
                )
            ],
            "iterations": state.get("iterations", 0) + 1,
        }

    prompt_messages: list[BaseMessage] = [
        SystemMessage(content=AGENT_SYSTEM_PROMPT),
        *state.get("messages", []),
    ]

    try:
        ai_msg = await ainvoke_llm_with_retry(llm_with_tools, prompt_messages)
    except Exception as exc:
        logger.error("agent_router LLM call failed: %s", exc)
        err_lower = str(exc).lower()
        if "api key" in err_lower or "api_key" in err_lower or "unauthenticated" in err_lower:
            env_var, _ = cfg.active_llm_key_info()
            return {
                "missing_key": env_var,
                "messages": [
                    AIMessage(
                        content=(
                            f"Authentication failed for `{env_var}`. Please verify your API key "
                            "in `.env` and restart the app."
                        )
                    )
                ],
                "iterations": state.get("iterations", 0) + 1,
            }
        return {
            "messages": [
                AIMessage(
                    content=(
                        "I ran into a temporary issue reaching the AI model provider. "
                        "Please try again in a few seconds."
                    )
                )
            ],
            "iterations": state.get("iterations", 0) + 1,
        }

    return {
        "messages": [ai_msg],
        "iterations": state.get("iterations", 0) + 1,
    }


def route_after_agent(state: AgentState) -> Literal["tool_node", "output_guardrail"]:
    """Conditional edge: execute tool calls or proceed to final output guardrail."""
    cfg = get_settings()
    if state.get("iterations", 0) >= cfg.agent_max_iterations:
        logger.warning("Reached max agent iterations (%d); routing to output_guardrail.", cfg.agent_max_iterations)
        return "output_guardrail"

    messages = state.get("messages", [])
    if not messages:
        return "output_guardrail"

    last = messages[-1]
    if isinstance(last, AIMessage) and getattr(last, "tool_calls", None):
        return "tool_node"
    return "output_guardrail"


async def tool_node(state: AgentState) -> dict[str, Any]:
    """Node 4: Execute requested RAG / MCP tools and collect structured citations & ticket state."""
    messages = state.get("messages", [])
    last = messages[-1]
    tool_calls = getattr(last, "tool_calls", []) if isinstance(last, AIMessage) else []

    new_tool_messages: list[ToolMessage] = []
    tools_used = list(state.get("tools_used", []))
    sources = list(state.get("sources", []))
    ticket_created = state.get("ticket_created")
    seen_citations = {(s["source_file"], s["section_title"]) for s in sources}

    for call in tool_calls:
        name = call.get("name", "")
        args = call.get("args", {}) or {}
        call_id = call.get("id", name)

        tool_fn = TOOLS_BY_NAME.get(name)
        if not tool_fn:
            output: dict[str, Any] = {"error": f"Unknown tool '{name}'."}
        else:
            try:
                raw_out = await tool_fn.ainvoke(args)
                output = raw_out if isinstance(raw_out, dict) else {"result": raw_out}
            except Exception as exc:
                logger.error("Tool '%s' execution error: %s", name, exc)
                output = {"error": str(exc)}

        # Record human-readable tool badge label
        if name in RAG_TOOL_NAMES:
            label = f"RAG: {name}"
        elif name in MCP_TOOL_NAMES:
            label = f"MCP: {name}"
        else:
            label = name
        if label not in tools_used:
            tools_used.append(label)

        # Capture structured policy citations from RAG hits
        if name == "search_policy_docs" and output.get("found"):
            for chunk in output.get("chunks", []):
                key = (chunk.get("source_file", ""), chunk.get("section_title", ""))
                if key not in seen_citations and key[0]:
                    seen_citations.add(key)
                    excerpt_raw = str(chunk.get("content", ""))
                    # Strip the synthetic Document/Section header for crisp UI previews
                    excerpt = excerpt_raw.split("\n\n", 1)[-1][:220].strip()
                    sources.append(
                        {
                            "source_file": key[0],
                            "section_title": key[1],
                            "score": float(chunk.get("score", 0.0)),
                            "chunk_index": chunk.get("chunk_index"),
                            "excerpt": excerpt,
                        }
                    )

        # Capture newly created ticket so the UI sidebar updates live
        if name == "create_ticket" and output.get("created") is True:
            ticket_created = {
                k: v
                for k, v in output.items()
                if k in ("ticket_id", "employee_id", "category", "priority", "subject", "status", "created_at")
            }

        new_tool_messages.append(
            ToolMessage(
                content=json.dumps(output, default=str),
                name=name,
                tool_call_id=call_id,
            )
        )

    return {
        "messages": new_tool_messages,
        "tools_used": tools_used,
        "sources": sources,
        "ticket_created": ticket_created,
    }


async def output_guardrail_node(state: AgentState) -> dict[str, Any]:
    """Node 5: Run final Presidio + regex PII redaction before returning the answer."""
    messages = state.get("messages", [])
    raw_answer = ""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            extracted = _extract_text_content(msg.content)
            if extracted:
                raw_answer = extracted
                break

    if not raw_answer:
        raw_answer = (
            "I wasn't able to formulate a grounded answer for that request. "
            "Could you rephrase it or let me know if you'd like to raise an HR/IT support ticket?"
        )

    out_res = run_output_guardrail(raw_answer)
    pii_redacted = bool(state.get("pii_redacted", False) or out_res.pii_redacted)
    pii_types = sorted(
        set(state.get("pii_types_detected", [])) | set(out_res.pii_types_detected)
    )

    return {
        "final_answer": out_res.sanitized_answer,
        "pii_redacted": pii_redacted,
        "pii_types_detected": pii_types,
    }


@lru_cache(maxsize=1)
def build_agent_graph():
    """Compile and cache the explicit LangGraph StateGraph."""
    workflow = StateGraph(AgentState)

    workflow.add_node("input_guardrail", input_guardrail_node)
    workflow.add_node("refusal_node", refusal_node)
    workflow.add_node("agent_router", agent_router_node)
    workflow.add_node("tool_node", tool_node)
    workflow.add_node("output_guardrail", output_guardrail_node)

    workflow.set_entry_point("input_guardrail")
    workflow.add_conditional_edges(
        "input_guardrail",
        route_after_input_guardrail,
        {
            "refusal_node": "refusal_node",
            "agent_router": "agent_router",
        },
    )
    workflow.add_edge("refusal_node", END)
    workflow.add_conditional_edges(
        "agent_router",
        route_after_agent,
        {
            "tool_node": "tool_node",
            "output_guardrail": "output_guardrail",
        },
    )
    workflow.add_edge("tool_node", "agent_router")
    workflow.add_edge("output_guardrail", END)

    return workflow.compile()


async def run_deskline_agent(
    user_message: str,
    history: Optional[list[ChatHistoryItem]] = None,
    employee_id: Optional[str] = None,
) -> AgentResponse:
    """Execute one turn through the full Deskline LangGraph pipeline."""
    graph = build_agent_graph()

    prior_messages: list[BaseMessage] = []
    if history:
        # Cap history window to last 8 messages and redact any PII inside prior user turns
        from app.guardrails.pii import redact_pii

        for item in history[-8:]:
            safe_content = redact_pii(item.content).text
            if item.role == "user":
                prior_messages.append(HumanMessage(content=safe_content))
            else:
                prior_messages.append(AIMessage(content=safe_content))

    contextual_input = user_message.strip()
    if employee_id and employee_id.strip():
        contextual_input = f"[User Employee Context: {employee_id.strip().upper()}] {contextual_input}"

    initial_state: AgentState = {
        "messages": prior_messages,
        "user_input": contextual_input,
        "sanitized_input": "",
        "has_prior_context": bool(prior_messages),
        "guardrail_status": "passed",
        "guardrail_reason": "",
        "pii_redacted": False,
        "pii_types_detected": [],
        "missing_key": None,
        "tools_used": [],
        "sources": [],
        "ticket_created": None,
        "iterations": 0,
        "final_answer": "",
    }

    final_state = await graph.ainvoke(initial_state)

    citations = [
        SourceCitation(
            source_file=s["source_file"],
            section_title=s["section_title"],
            score=float(s.get("score", 0.0)),
            chunk_index=s.get("chunk_index"),
            excerpt=s.get("excerpt"),
        )
        for s in final_state.get("sources", [])
    ]

    return AgentResponse(
        answer=final_state.get("final_answer", ""),
        sources=citations,
        guardrail_status=final_state.get("guardrail_status", "passed"),
        guardrail_reason=final_state.get("guardrail_reason") or None,
        pii_redacted=bool(final_state.get("pii_redacted", False)),
        pii_types_detected=list(final_state.get("pii_types_detected", [])),
        tools_used=list(final_state.get("tools_used", [])),
        ticket_created=final_state.get("ticket_created"),
        missing_key=final_state.get("missing_key"),
    )
