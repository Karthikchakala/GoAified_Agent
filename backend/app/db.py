"""Lightweight Postgres helpers for RAG queries and status checks."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

from app.config import get_settings

logger = logging.getLogger("deskline.db")


@contextmanager
def get_db_conn() -> Iterator[psycopg.Connection]:
    settings = get_settings()
    with psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=5) as conn:
        yield conn


def get_rag_stats() -> tuple[int, int]:
    """Return (distinct_policy_files, total_chunks) from rag.policy_chunks."""
    try:
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(DISTINCT source_file) AS doc_count,
                        COUNT(*) AS chunk_count
                    FROM rag.policy_chunks
                    """
                )
                row = cur.fetchone()
                if not row:
                    return 0, 0
                return int(row["doc_count"] or 0), int(row["chunk_count"] or 0)
    except Exception as exc:
        logger.warning("Could not read RAG stats: %s", exc)
        return 0, 0
