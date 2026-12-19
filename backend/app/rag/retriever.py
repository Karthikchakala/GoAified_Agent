"""pgvector cosine-similarity retriever with configurable relevance threshold."""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.config import get_settings
from app.db import get_db_conn
from app.providers.embedding_provider import get_embedding_provider

logger = logging.getLogger("deskline.rag.retriever")


def _format_vector(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.8f}" for x in vec) + "]"


def search_policies(
    query: str,
    top_k: Optional[int] = None,
    score_threshold: Optional[float] = None,
) -> dict[str, Any]:
    """Search HR & IT policy chunks via pgvector cosine similarity.

    Returns only chunks meeting `RAG_SCORE_THRESHOLD`. If none pass, returns
    `found: False` so the agent refuses to hallucinate and offers a ticket.
    """
    settings = get_settings()
    k = top_k if top_k is not None else settings.rag_top_k
    threshold = (
        score_threshold
        if score_threshold is not None
        else settings.rag_score_threshold
    )

    clean_query = (query or "").strip()
    if not clean_query:
        return {"found": False, "query": query, "threshold": threshold, "chunks": []}

    embedder = get_embedding_provider(settings)
    query_vec = embedder.embed_query(clean_query)
    vec_literal = _format_vector(query_vec)

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    source_file,
                    section_title,
                    chunk_index,
                    content,
                    ROUND((1 - (embedding <=> %s::vector))::numeric, 4) AS score
                FROM rag.policy_chunks
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (vec_literal, vec_literal, max(1, min(int(k), 12))),
            )
            rows = cur.fetchall()

    raw_best = float(rows[0]["score"]) if rows else 0.0
    matched: list[dict[str, Any]] = []
    for row in rows:
        score = float(row["score"])
        if score >= threshold:
            matched.append(
                {
                    "source_file": row["source_file"],
                    "section_title": row["section_title"],
                    "chunk_index": int(row["chunk_index"]),
                    "score": score,
                    "citation": f"[Source: {row['source_file']} — Section: {row['section_title']}]",
                    "content": row["content"],
                }
            )

    logger.info(
        "RAG search query='%s' best_score=%.4f threshold=%.2f matched=%d/%d",
        clean_query[:80],
        raw_best,
        threshold,
        len(matched),
        len(rows),
    )

    if not matched:
        return {
            "found": False,
            "query": clean_query,
            "threshold": threshold,
            "best_score": raw_best,
            "chunks": [],
            "message": (
                "No relevant HR or IT policy section met the similarity threshold "
                f"({threshold:.2f}; best match was {raw_best:.2f}). "
                "Do NOT invent policy details. Explicitly state that this policy is "
                "not found in the knowledge base and offer to raise a support ticket."
            ),
        }

    return {
        "found": True,
        "query": clean_query,
        "threshold": threshold,
        "best_score": raw_best,
        "chunks": matched,
    }
