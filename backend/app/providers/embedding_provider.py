"""Swappable embedding provider abstraction.

Supports via `.env`:
- EMBEDDING_PROVIDER=fastembed  (default, local CPU BAAI/bge-small-en-v1.5, 384-dim, zero API quota)
- EMBEDDING_PROVIDER=gemini     (Google Generative AI embeddings)
- EMBEDDING_PROVIDER=openai     (OpenAI embeddings)
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Protocol

from app.config import Settings, get_settings, is_real_api_key
from app.providers.llm_provider import MissingAPIKeyError

logger = logging.getLogger("deskline.providers.embeddings")


class EmbeddingProvider(Protocol):
    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        ...

    def embed_query(self, text: str) -> list[float]:
        ...


class FastEmbedProvider:
    """Local CPU embeddings via fastembed (no API key or external quota needed)."""

    def __init__(self, model_name: str, expected_dim: int = 384) -> None:
        from fastembed import TextEmbedding

        cache_dir = os.getenv("FASTEMBED_CACHE_PATH")
        logger.info("Loading local fastembed model: %s (cache=%s)", model_name, cache_dir)
        kwargs = {"model_name": model_name}
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
            kwargs["cache_dir"] = cache_dir
        self._model = TextEmbedding(**kwargs)
        self.model_name = model_name
        self.dimension = expected_dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return [vec.tolist() for vec in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()


class GeminiEmbeddingProvider:
    """Google AI Studio embeddings (requires GEMINI_API_KEY)."""

    def __init__(self, model_name: str, api_key: str, expected_dim: int = 384) -> None:
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        self._client = GoogleGenerativeAIEmbeddings(
            model=model_name,
            google_api_key=api_key,
            output_dimensionality=expected_dim,
        )
        self.model_name = model_name
        self.dimension = expected_dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._client.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._client.embed_query(text)


class OpenAIEmbeddingProvider:
    """OpenAI embeddings (requires OPENAI_API_KEY)."""

    def __init__(self, model_name: str, api_key: str, expected_dim: int = 384) -> None:
        from langchain_openai import OpenAIEmbeddings

        self._client = OpenAIEmbeddings(
            model=model_name,
            api_key=api_key,
            dimensions=expected_dim,
        )
        self.model_name = model_name
        self.dimension = expected_dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._client.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._client.embed_query(text)


@lru_cache(maxsize=1)
def _cached_provider(
    provider: str, model_name: str, expected_dim: int, api_key: str
) -> EmbeddingProvider:
    if provider == "fastembed":
        return FastEmbedProvider(model_name=model_name, expected_dim=expected_dim)
    if provider == "gemini":
        if not is_real_api_key(api_key):
            raise MissingAPIKeyError("GEMINI_API_KEY", "gemini-embeddings")
        return GeminiEmbeddingProvider(
            model_name=model_name, api_key=api_key, expected_dim=expected_dim
        )
    if provider == "openai":
        if not is_real_api_key(api_key):
            raise MissingAPIKeyError("OPENAI_API_KEY", "openai-embeddings")
        return OpenAIEmbeddingProvider(
            model_name=model_name, api_key=api_key, expected_dim=expected_dim
        )
    raise ValueError(
        f"Unsupported EMBEDDING_PROVIDER '{provider}'. Expected: fastembed, gemini, openai."
    )


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    cfg = settings or get_settings()
    provider = cfg.embedding_provider.strip().lower()
    api_key = ""
    if provider == "gemini":
        api_key = cfg.gemini_api_key or ""
    elif provider == "openai":
        api_key = cfg.openai_api_key or ""
    return _cached_provider(provider, cfg.embedding_model, cfg.embedding_dim, api_key)
