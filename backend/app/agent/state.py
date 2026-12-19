"""Typed state definition for the Deskline LangGraph StateGraph."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional
from typing_extensions import TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


GuardrailStatus = Literal["passed", "blocked_injection", "blocked_off_topic"]


class AgentState(TypedDict):
    # Conversation messages exchanged between user, router, and tools
    messages: Annotated[list[BaseMessage], add_messages]

    # Raw incoming user input (cleared/never logged once sanitized in input_guardrail)
    user_input: str
    sanitized_input: str
    has_prior_context: bool

    # Guardrail tracking
    guardrail_status: GuardrailStatus
    guardrail_reason: str
    pii_redacted: bool
    pii_types_detected: list[str]
    missing_key: Optional[str]

    # Tool & grounding metadata
    tools_used: list[str]
    sources: list[dict[str, Any]]
    ticket_created: Optional[dict[str, Any]]
    iterations: int

    # Final safe output
    final_answer: str
