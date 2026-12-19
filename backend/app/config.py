"""Centralized configuration loaded from environment variables / `.env`.

Provides safe detection for placeholder API keys so the app boots gracefully
without live keys at build time.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


_PLACEHOLDER_MARKERS = (
    "your-gemini-api-key",
    "your-groq-api-key",
    "your-openai-api-key",
    "your_api_key",
    "your-api-key",
    "replace_me",
    "changeme",
    "placeholder",
    "<your",
    "todo",
)


def is_real_api_key(value: Optional[str]) -> bool:
    """Return True only when an API key looks like a configured credential."""
    if not value:
        return False
    stripped = value.strip()
    if len(stripped) < 10:
        return False
    lowered = stripped.lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        return False
    return True


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # LLM settings
    llm_provider: str = "gemini"  # gemini | groq | openai
    llm_model: str = "gemini-3.5-flash-lite"
    guardrail_model: str = "gemini-3.1-flash-lite"
    llm_temperature: float = 0.1

    # API Keys
    gemini_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None

    # Embeddings
    embedding_provider: str = "fastembed"  # fastembed | gemini | openai
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    # Voice
    stt_provider: str = "groq"  # groq | faster_whisper
    stt_model: str = "whisper-large-v3-turbo"
    tts_provider: str = "edge"  # edge
    tts_voice: str = "en-IN-NeerjaNeural"

    # RAG
    rag_top_k: int = 4
    rag_score_threshold: float = 0.73
    policies_dir: str = str(Path(__file__).resolve().parents[2] / "data" / "policies")

    # Postgres
    database_url: str = "postgresql://postgres:deskline_admin_change_me@postgres:5432/deskline"
    mcp_readonly_db_url: str = (
        "postgresql://mcp_readonly:mcp_readonly_change_me@postgres:5432/deskline"
    )
    ticket_writer_db_url: str = (
        "postgresql://ticket_writer:ticket_writer_change_me@postgres:5432/deskline"
    )

    # MCP server
    mcp_server_url: str = "http://mcp-server:8001/mcp"

    # App runtime
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    agent_max_iterations: int = 6

    def active_llm_key_info(self) -> tuple[str, bool]:
        provider = self.llm_provider.strip().lower()
        if provider == "gemini":
            return "GEMINI_API_KEY", is_real_api_key(self.gemini_api_key)
        if provider == "groq":
            return "GROQ_API_KEY", is_real_api_key(self.groq_api_key)
        if provider == "openai":
            return "OPENAI_API_KEY", is_real_api_key(self.openai_api_key)
        return f"{provider.upper()}_API_KEY", False

    def active_stt_key_info(self) -> tuple[str, bool]:
        provider = self.stt_provider.strip().lower()
        if provider == "groq":
            return "GROQ_API_KEY", is_real_api_key(self.groq_api_key)
        if provider == "faster_whisper":
            return "NONE (local)", True
        return f"{provider.upper()}_API_KEY", False

    def active_embedding_key_info(self) -> tuple[str, bool]:
        provider = self.embedding_provider.strip().lower()
        if provider == "fastembed":
            return "NONE (local CPU)", True
        if provider == "gemini":
            return "GEMINI_API_KEY", is_real_api_key(self.gemini_api_key)
        if provider == "openai":
            return "OPENAI_API_KEY", is_real_api_key(self.openai_api_key)
        return f"{provider.upper()}_API_KEY", False

    def missing_keys(self) -> list[str]:
        missing: list[str] = []
        llm_env, llm_ok = self.active_llm_key_info()
        if not llm_ok and llm_env not in missing:
            missing.append(llm_env)
        stt_env, stt_ok = self.active_stt_key_info()
        if not stt_ok and stt_env not in missing:
            missing.append(stt_env)
        emb_env, emb_ok = self.active_embedding_key_info()
        if not emb_ok and emb_env not in missing:
            missing.append(emb_env)
        return missing


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # Allow tests / scripts to override FASTEMBED_CACHE_PATH gracefully
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    return Settings()
