"""Swappable LLM provider factory with tenacity retry/backoff for HTTP 429 limits.

Supports via `.env`:
- LLM_PROVIDER=gemini  (default, Google AI Studio via langchain-google-genai)
- LLM_PROVIDER=groq    (Groq Cloud via langchain-groq)
- LLM_PROVIDER=openai  (OpenAI via langchain-openai)
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.config import Settings, get_settings, is_real_api_key

logger = logging.getLogger("deskline.providers.llm")


class MissingAPIKeyError(RuntimeError):
    """Raised when the active provider requires an API key that is missing or placeholder."""

    def __init__(self, env_var: str, provider: str) -> None:
        self.env_var = env_var
        self.provider = provider
        super().__init__(
            f"Missing or placeholder API key `{env_var}` for provider `{provider}`. "
            f"Add it to your `.env` file and restart the service."
        )


def is_rate_limit_error(exc: BaseException) -> bool:
    """Detect HTTP 429 / quota / rate-limit exceptions across Gemini, Groq, and OpenAI SDKs."""
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    status_code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status_code == 429:
        return True
    rate_markers = (
        "429",
        "rate limit",
        "rate_limit",
        "ratelimit",
        "resource_exhausted",
        "resourceexhausted",
        "too many requests",
        "quota exceeded",
    )
    return any(m in name or m in message for m in rate_markers)


def get_llm(
    *,
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    provider: Optional[str] = None,
    json_mode: bool = False,
    settings: Optional[Settings] = None,
) -> BaseChatModel:
    """Instantiate a chat model according to `.env` provider settings."""
    cfg = settings or get_settings()
    active_provider = (provider or cfg.llm_provider).strip().lower()
    active_model = model or cfg.llm_model
    active_temp = cfg.llm_temperature if temperature is None else temperature

    if active_provider == "gemini":
        if not is_real_api_key(cfg.gemini_api_key):
            raise MissingAPIKeyError("GEMINI_API_KEY", "gemini")
        from langchain_google_genai import ChatGoogleGenerativeAI

        kwargs: dict[str, Any] = {
            "model": active_model,
            "google_api_key": cfg.gemini_api_key,
            "temperature": active_temp,
            "max_retries": 0,  # Retries handled centrally by tenacity
        }
        if json_mode:
            kwargs["response_mime_type"] = "application/json"
        return ChatGoogleGenerativeAI(**kwargs)

    if active_provider == "groq":
        if not is_real_api_key(cfg.groq_api_key):
            raise MissingAPIKeyError("GROQ_API_KEY", "groq")
        from langchain_groq import ChatGroq

        kwargs = {
            "model": active_model,
            "api_key": cfg.groq_api_key,
            "temperature": active_temp,
            "max_retries": 0,
        }
        if json_mode:
            kwargs["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return ChatGroq(**kwargs)

    if active_provider == "openai":
        if not is_real_api_key(cfg.openai_api_key):
            raise MissingAPIKeyError("OPENAI_API_KEY", "openai")
        from langchain_openai import ChatOpenAI

        kwargs = {
            "model": active_model,
            "api_key": cfg.openai_api_key,
            "temperature": active_temp,
            "max_retries": 0,
        }
        if json_mode:
            kwargs["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return ChatOpenAI(**kwargs)

    raise ValueError(
        f"Unsupported LLM_PROVIDER '{active_provider}'. Expected one of: gemini, groq, openai."
    )


def get_guardrail_llm(settings: Optional[Settings] = None) -> BaseChatModel:
    """Instantiate the lightweight guardrail classifier LLM (strict JSON output)."""
    cfg = settings or get_settings()
    return get_llm(
        model=cfg.guardrail_model,
        temperature=0.0,
        json_mode=True,
        settings=cfg,
    )


@retry(
    retry=retry_if_exception(is_rate_limit_error),
    wait=wait_exponential(multiplier=1.5, min=2, max=20),
    stop=stop_after_attempt(4),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
def invoke_llm_with_retry(llm: Any, messages: Any, **kwargs: Any) -> Any:
    """Synchronously invoke an LLM runnable with exponential backoff on HTTP 429."""
    return llm.invoke(messages, **kwargs)


@retry(
    retry=retry_if_exception(is_rate_limit_error),
    wait=wait_exponential(multiplier=1.5, min=2, max=20),
    stop=stop_after_attempt(4),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True,
)
async def ainvoke_llm_with_retry(llm: Any, messages: Any, **kwargs: Any) -> Any:
    """Asynchronously invoke an LLM runnable with exponential backoff on HTTP 429."""
    return await llm.ainvoke(messages, **kwargs)
