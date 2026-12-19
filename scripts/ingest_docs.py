"""Idempotent policy document ingestion script for Deskline RAG (`rag.policy_chunks`).

Reads Markdown files from `POLICIES_DIR`, chunks them by `##` / `###` section
headings, computes embeddings using the configured `EMBEDDING_PROVIDER`
(default: local CPU fastembed `BAAI/bge-small-en-v1.5`), and upserts into
PostgreSQL pgvector cleanly without duplicating rows on repeated runs.

Usage:
    python scripts/ingest_docs.py
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

# Support running both from repo root (`python scripts/ingest_docs.py`) and
# inside Docker container (`/app/scripts/ingest_docs.py`).
_HERE = Path(__file__).resolve()
_CANDIDATE_ROOTS = [_HERE.parents[1] / "backend", _HERE.parents[1]]
for _root in _CANDIDATE_ROOTS:
    if (_root / "app").exists() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

import psycopg
from psycopg.rows import dict_row

from app.config import get_settings
from app.providers.embedding_provider import get_embedding_provider
from app.rag.chunker import load_and_chunk_policies

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | ingest_docs | %(message)s",
)
logger = logging.getLogger("deskline.ingest")


def _format_vector(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.8f}" for x in vec) + "]"


def _ensure_rag_schema(conn: psycopg.Connection, dim: int) -> None:
    with conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        cur.execute("CREATE SCHEMA IF NOT EXISTS rag;")
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS rag.policy_chunks (
                chunk_id       BIGSERIAL PRIMARY KEY,
                source_file    VARCHAR(160) NOT NULL,
                section_title  VARCHAR(240) NOT NULL,
                chunk_index    INTEGER      NOT NULL,
                content        TEXT         NOT NULL,
                content_hash   CHAR(64)     NOT NULL,
                embedding      vector({int(dim)}) NOT NULL,
                metadata       JSONB        NOT NULL DEFAULT '{{}}'::JSONB,
                created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
                updated_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
                UNIQUE (source_file, chunk_index)
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_policy_chunks_source
                ON rag.policy_chunks(source_file);
            """
        )
    conn.commit()


def _wait_for_db(db_url: str, max_attempts: int = 15) -> None:
    for attempt in range(1, max_attempts + 1):
        try:
            with psycopg.connect(db_url, connect_timeout=4) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                return
        except Exception as exc:
            if attempt == max_attempts:
                raise
            logger.info("Waiting for Postgres (%d/%d): %s", attempt, max_attempts, exc)
            time.sleep(2)


def ingest() -> dict[str, int]:
    settings = get_settings()
    policies_dir = Path(settings.policies_dir)
    if not policies_dir.exists():
        # Fallback for running locally from repo root when POLICIES_DIR=/app/data/policies
        local_fallback = _HERE.parents[1] / "data" / "policies"
        if local_fallback.exists():
            policies_dir = local_fallback

    logger.info("Loading policy documents from: %s", policies_dir)
    chunks = load_and_chunk_policies(policies_dir)
    if not chunks:
        logger.warning("No Markdown policy chunks found in %s", policies_dir)
        return {"files": 0, "chunks_total": 0, "inserted_or_updated": 0, "skipped_unchanged": 0}

    _wait_for_db(settings.database_url)

    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        _ensure_rag_schema(conn, settings.embedding_dim)

        with conn.cursor() as cur:
            cur.execute(
                "SELECT source_file, chunk_index, content_hash FROM rag.policy_chunks"
            )
            existing = {
                (r["source_file"], int(r["chunk_index"])): r["content_hash"]
                for r in cur.fetchall()
            }

        to_embed = [
            c for c in chunks if existing.get((c.source_file, c.chunk_index)) != c.content_hash
        ]
        skipped = len(chunks) - len(to_embed)

        if to_embed:
            logger.info(
                "Embedding %d new/changed chunks via provider='%s' model='%s'...",
                len(to_embed),
                settings.embedding_provider,
                settings.embedding_model,
            )
            embedder = get_embedding_provider(settings)
            vectors = embedder.embed_documents([c.content for c in to_embed])

            with conn.cursor() as cur:
                for chunk, vec in zip(to_embed, vectors):
                    if len(vec) != settings.embedding_dim:
                        raise ValueError(
                            f"Embedding dimension mismatch for {chunk.source_file}: "
                            f"got {len(vec)}, expected {settings.embedding_dim}."
                        )
                    cur.execute(
                        """
                        INSERT INTO rag.policy_chunks (
                            source_file, section_title, chunk_index,
                            content, content_hash, embedding, metadata, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s::vector, %s::jsonb, NOW())
                        ON CONFLICT (source_file, chunk_index) DO UPDATE SET
                            section_title = EXCLUDED.section_title,
                            content       = EXCLUDED.content,
                            content_hash  = EXCLUDED.content_hash,
                            embedding     = EXCLUDED.embedding,
                            metadata      = EXCLUDED.metadata,
                            updated_at    = NOW()
                        """,
                        (
                            chunk.source_file,
                            chunk.section_title,
                            chunk.chunk_index,
                            chunk.content,
                            chunk.content_hash,
                            _format_vector(vec),
                            json.dumps(chunk.metadata),
                        ),
                    )
        else:
            logger.info("All %d policy chunks are already up to date.", len(chunks))

        # Remove stale chunks belonging to deleted/shortened policy files
        valid_keys = {(c.source_file, c.chunk_index) for c in chunks}
        stale_keys = [k for k in existing.keys() if k not in valid_keys]
        if stale_keys:
            with conn.cursor() as cur:
                for src, idx in stale_keys:
                    cur.execute(
                        "DELETE FROM rag.policy_chunks WHERE source_file = %s AND chunk_index = %s",
                        (src, idx),
                    )
            logger.info("Removed %d stale chunks.", len(stale_keys))

        conn.commit()

    unique_files = len({c.source_file for c in chunks})
    stats = {
        "files": unique_files,
        "chunks_total": len(chunks),
        "inserted_or_updated": len(to_embed),
        "skipped_unchanged": skipped,
        "stale_removed": len(stale_keys),
    }
    logger.info("Ingestion complete: %s", stats)
    return stats


if __name__ == "__main__":
    ingest()
