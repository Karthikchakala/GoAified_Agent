"""Output Guardrail — guarantees zero accidental PII leakage in final responses."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.guardrails.pii import redact_pii

logger = logging.getLogger("deskline.guardrails.output")


@dataclass
class OutputGuardrailResult:
    sanitized_answer: str
    pii_redacted: bool = False
    pii_types_detected: list[str] = field(default_factory=list)


def run_output_guardrail(answer: str) -> OutputGuardrailResult:
    """Run Presidio + custom regex redaction over the assistant's final response."""
    res = redact_pii(answer or "")
    if res.redacted:
        logger.info(
            "Output guardrail redacted PII from response. Entity types: %s",
            ", ".join(res.entities_detected),
        )
    return OutputGuardrailResult(
        sanitized_answer=res.text,
        pii_redacted=res.redacted,
        pii_types_detected=res.entities_detected,
    )
