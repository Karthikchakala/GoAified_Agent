"""Section-aware Markdown chunker for Deskline HR & IT policy documents."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path


_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


@dataclass
class PolicyChunk:
    source_file: str
    section_title: str
    chunk_index: int
    content: str
    content_hash: str
    metadata: dict[str, str | int] = field(default_factory=dict)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_markdown_file(path: Path) -> list[PolicyChunk]:
    """Split a Markdown policy file by `##` / `###` headings with rich metadata."""
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []

    source_file = path.name
    doc_title = source_file.replace(".md", "").replace("_", " ").title()
    current_h2: str | None = None
    current_section: str = "Overview"
    buffer: list[str] = []
    sections: list[tuple[str, str]] = []

    def _flush() -> None:
        text = "\n".join(buffer).strip()
        if text:
            sections.append((current_section, text))
        buffer.clear()

    for line in raw.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            hashes, heading_text = match.group(1), match.group(2).strip()
            level = len(hashes)
            if level == 1:
                # Document H1 title
                doc_title = heading_text
                # Keep preamble metadata out unless substantial later
                continue
            if level == 2:
                _flush()
                current_h2 = heading_text
                current_section = heading_text
                continue
            if level == 3:
                _flush()
                if current_h2:
                    current_section = f"{current_h2} — {heading_text}"
                else:
                    current_section = heading_text
                continue
        buffer.append(line)

    _flush()

    chunks: list[PolicyChunk] = []
    for idx, (section_title, body) in enumerate(sections):
        # Skip metadata-only header preambles (Document ID / Effective Date / Owner)
        if section_title == "Overview" and (len(body) < 80 or "Document ID:" in body):
            continue

        enriched_content = (
            f"Document: {doc_title} ({source_file})\n"
            f"Section: {section_title}\n\n"
            f"{body}"
        ).strip()

        chunks.append(
            PolicyChunk(
                source_file=source_file,
                section_title=section_title,
                chunk_index=idx,
                content=enriched_content,
                content_hash=_sha256(enriched_content),
                metadata={
                    "source_file": source_file,
                    "doc_title": doc_title,
                    "section_title": section_title,
                    "chunk_index": idx,
                },
            )
        )

    # Re-index sequentially from 0 so UNIQUE(source_file, chunk_index) stays tidy
    for new_idx, chunk in enumerate(chunks):
        chunk.chunk_index = new_idx
        chunk.metadata["chunk_index"] = new_idx

    return chunks


def load_and_chunk_policies(policies_dir: str | Path) -> list[PolicyChunk]:
    """Load and chunk every Markdown file in the policy directory."""
    directory = Path(policies_dir)
    if not directory.exists():
        return []
    all_chunks: list[PolicyChunk] = []
    for md_file in sorted(directory.glob("*.md")):
        all_chunks.extend(chunk_markdown_file(md_file))
    return all_chunks
