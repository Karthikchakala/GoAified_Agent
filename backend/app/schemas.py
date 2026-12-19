"""Pydantic API request/response schemas."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


GuardrailStatus = Literal["passed", "blocked_injection", "blocked_off_topic"]


class SourceCitation(BaseModel):
    source_file: str
    section_title: str
    score: float
    chunk_index: Optional[int] = None
    excerpt: Optional[str] = None


class ChatHistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    history: list[ChatHistoryItem] = Field(default_factory=list)
    employee_id: Optional[str] = None


class AgentResponse(BaseModel):
    answer: str
    sources: list[SourceCitation] = Field(default_factory=list)
    guardrail_status: GuardrailStatus = "passed"
    guardrail_reason: Optional[str] = None
    pii_redacted: bool = False
    pii_types_detected: list[str] = Field(default_factory=list)
    tools_used: list[str] = Field(default_factory=list)
    ticket_created: Optional[dict[str, Any]] = None
    missing_key: Optional[str] = None


class VoiceResponse(AgentResponse):
    transcript: str = ""
    tts_text: str = ""
    audio_base64: Optional[str] = None
    audio_mime_type: str = "audio/mpeg"
    stt_provider: Optional[str] = None
    tts_provider: Optional[str] = None
    tts_error: Optional[str] = None


class TicketItem(BaseModel):
    ticket_id: str
    employee_id: str
    category: str
    priority: str
    subject: str
    description: str
    status: str
    created_at: str


class SystemStatusResponse(BaseModel):
    status: str
    llm_provider: str
    llm_model: str
    guardrail_model: str
    embedding_provider: str
    embedding_model: str
    stt_provider: str
    stt_model: str
    tts_provider: str
    tts_voice: str
    rag_docs_count: int
    rag_chunks_count: int
    mcp_connected: bool
    mcp_tools: list[str]
    guardrails_active: bool = True
    configured_keys: dict[str, bool]
    missing_keys: list[str]
