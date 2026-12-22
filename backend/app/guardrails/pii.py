"""PII detection and redaction using Microsoft Presidio + custom Indian & global regexes.

Protects both LLM inputs (before leaving the app or hitting logs) and final
assistant outputs (preventing accidental leakage from tools or policy docs).

Intentionally focuses on sensitive PII identifiers (email, phone, PAN, Aadhaar,
SSN, credit card, bank account/IFSC/IBAN, IP) so legitimate work directory
fields (employee name, department, location, employee ID `E102`, ticket ID
`HD-1001`, asset serial numbers) remain readable.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

logger = logging.getLogger("deskline.guardrails.pii")


@dataclass
class RedactionResult:
    text: str
    redacted: bool
    entities_detected: list[str]


_ENTITY_PLACEHOLDERS: dict[str, str] = {
    "EMAIL_ADDRESS": "[REDACTED_EMAIL]",
    "PHONE_NUMBER": "[REDACTED_PHONE]",
    "IN_PAN": "[REDACTED_ID]",
    "IN_AADHAAR": "[REDACTED_ID]",
    "US_SSN": "[REDACTED_ID]",
    "US_ITIN": "[REDACTED_ID]",
    "CREDIT_CARD": "[REDACTED_CARD]",
    "IBAN_CODE": "[REDACTED_BANK_ACCOUNT]",
    "IN_IFSC": "[REDACTED_BANK_ACCOUNT]",
    "BANK_ACCOUNT": "[REDACTED_BANK_ACCOUNT]",
    "US_BANK_NUMBER": "[REDACTED_BANK_ACCOUNT]",
    "CRYPTO": "[REDACTED_ID]",
}

_PRESIDIO_ENTITIES = [
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD",
    "IBAN_CODE",
    "US_BANK_NUMBER",
    "US_SSN",
    "US_ITIN",
    "IN_PAN",
    "IN_AADHAAR",
    "IN_IFSC",
    "BANK_ACCOUNT",
    "CRYPTO",
]


def _luhn_valid(number_str: str) -> bool:
    digits = [int(c) for c in number_str if c.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    checksum = 0
    parity = len(digits) % 2
    for idx, d in enumerate(digits):
        if idx % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


# High-precision regex patterns for Indian & global PII (used both as custom
# Presidio recognizers and as a guaranteed defense-in-depth fallback pass).
_REGEX_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "EMAIL_ADDRESS",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "EMAIL_ADDRESS",
        re.compile(
            r"(?i)\b[A-Za-z0-9._%+\-]+\s+at\s+[A-Za-z0-9.\-]+\.(?:com|io|org|net|in|co|edu|gov)\b"
        ),
        "[REDACTED_EMAIL]",
    ),
    (
        "IN_PAN",
        re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"),
        "[REDACTED_ID]",
    ),
    (
        "US_SSN",
        re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
        "[REDACTED_ID]",
    ),
    (
        "IN_AADHAAR",
        re.compile(r"\b[2-9]\d{3}[\s\-]\d{4}[\s\-]\d{4}\b"),
        "[REDACTED_ID]",
    ),
    (
        "IN_AADHAAR",
        re.compile(r"(?i)(?:aadhaar|aadhar|uid)\s*(?:number|no\.?|#|:)?\s*([2-9]\d{11})\b"),
        "[REDACTED_ID]",
    ),
    (
        "IN_IFSC",
        re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"),
        "[REDACTED_BANK_ACCOUNT]",
    ),
    (
        "IBAN_CODE",
        re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
        "[REDACTED_BANK_ACCOUNT]",
    ),
    (
        "BANK_ACCOUNT",
        re.compile(
            r"(?i)(?:account\s*(?:number|no\.?|#)|a/c\s*(?:no\.?|#)?|acct\s*(?:no\.?|#)?|bank\s*(?:account|acct))\s*[:\-]?\s*(\d{9,18})\b"
        ),
        "[REDACTED_BANK_ACCOUNT]",
    ),
    (
        "PHONE_NUMBER",
        re.compile(
            r"(?<!\w)(?:\+91[\s\-]?|91[\s\-])?[6-9]\d{4}[\s\-]?\d{5}(?!\w)"
        ),
        "[REDACTED_PHONE]",
    ),
    (
        "PHONE_NUMBER",
        re.compile(
            r"(?<!\w)(?:\+?\d{1,3}[\s\-])?\(?\d{3}\)?[\s\-]\d{3}[\s\-]\d{4}(?!\w)"
        ),
        "[REDACTED_PHONE]",
    ),
]

_CREDIT_CARD_RE = re.compile(r"(?<!\d)(?:\d[\s\-]?){13,19}(?!\d)")


@lru_cache(maxsize=1)
def _load_presidio() -> tuple[Any | None, Any | None]:
    """Initialize Presidio analyzer + anonymizer with en_core_web_sm and custom recognizers."""
    try:
        from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_anonymizer import AnonymizerEngine

        nlp_config = {
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
        }
        nlp_engine = NlpEngineProvider(nlp_configuration=nlp_config).create_engine()
        analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])

        # Register custom Indian & global PII recognizers
        custom_recognizers = [
            PatternRecognizer(
                supported_entity="IN_PAN",
                name="indian_pan_recognizer",
                patterns=[Pattern("indian_pan", r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", 0.9)],
            ),
            PatternRecognizer(
                supported_entity="IN_AADHAAR",
                name="indian_aadhaar_recognizer",
                patterns=[
                    Pattern("aadhaar_grouped", r"\b[2-9]\d{3}[\s\-]\d{4}[\s\-]\d{4}\b", 0.85),
                    Pattern("aadhaar_plain", r"\b[2-9]\d{11}\b", 0.55),
                ],
                context=["aadhaar", "aadhar", "uid", "identity", "id"],
            ),
            PatternRecognizer(
                supported_entity="IN_IFSC",
                name="indian_ifsc_recognizer",
                patterns=[Pattern("indian_ifsc", r"\b[A-Z]{4}0[A-Z0-9]{6}\b", 0.85)],
            ),
            PatternRecognizer(
                supported_entity="BANK_ACCOUNT",
                name="bank_account_recognizer",
                patterns=[Pattern("bank_digits", r"\b\d{9,18}\b", 0.3)],
                context=["bank", "account", "acct", "a/c", "routing", "ifsc", "iban"],
            ),
            PatternRecognizer(
                supported_entity="PHONE_NUMBER",
                name="indian_phone_recognizer",
                patterns=[
                    Pattern(
                        "in_mobile",
                        r"(?<!\w)(?:\+91[\s\-]?|91[\s\-])?[6-9]\d{4}[\s\-]?\d{5}(?!\w)",
                        0.85,
                    )
                ],
            ),
        ]
        for rec in custom_recognizers:
            analyzer.registry.add_recognizer(rec)

        anonymizer = AnonymizerEngine()
        logger.info("Presidio initialized successfully with en_core_web_sm + custom recognizers.")
        return analyzer, anonymizer
    except Exception as exc:
        logger.warning(
            "Presidio unavailable (%s); falling back to strict regex PII redaction.", exc
        )
        return None, None


def _apply_regex_redaction(text: str) -> tuple[str, list[str]]:
    detected: list[str] = []
    updated = text

    # Credit cards with Luhn check first (avoids false positives on random long IDs)
    def _cc_replace(match: re.Match[str]) -> str:
        raw = match.group(0)
        if _luhn_valid(raw):
            detected.append("CREDIT_CARD")
            return "[REDACTED_CARD]"
        return raw

    updated = _CREDIT_CARD_RE.sub(_cc_replace, updated)

    for entity_name, pattern, placeholder in _REGEX_RULES:
        def _replace(match: re.Match[str], ent: str = entity_name, ph: str = placeholder) -> str:
            # Skip already-redacted placeholders
            if "[REDACTED_" in match.group(0):
                return match.group(0)
            detected.append(ent)
            if match.lastindex:
                # Preserve label prefix like "account number: " while redacting value
                full = match.group(0)
                val = match.group(1)
                return full.replace(val, ph)
            return ph

        updated = pattern.sub(_replace, updated)

    return updated, detected


def redact_pii(text: str) -> RedactionResult:
    """Redact sensitive PII from text using Presidio + custom regex safety pass."""
    if not text:
        return RedactionResult(text=text, redacted=False, entities_detected=[])

    detected: set[str] = set()
    working = text

    analyzer, anonymizer = _load_presidio()
    if analyzer is not None and anonymizer is not None:
        try:
            from presidio_anonymizer.entities import OperatorConfig

            results = analyzer.analyze(
                text=working,
                language="en",
                entities=_PRESIDIO_ENTITIES,
                score_threshold=0.45,
            )
            if results:
                for res in results:
                    detected.add(res.entity_type)
                operators = {
                    ent: OperatorConfig("replace", {"new_value": placeholder})
                    for ent, placeholder in _ENTITY_PLACEHOLDERS.items()
                }
                operators["DEFAULT"] = OperatorConfig(
                    "replace", {"new_value": "[REDACTED_ID]"}
                )
                anonymized = anonymizer.anonymize(
                    text=working,
                    analyzer_results=results,
                    operators=operators,
                )
                working = anonymized.text
        except Exception as exc:
            logger.warning("Presidio analysis failed; continuing with regex pass: %s", exc)

    # Guaranteed defense-in-depth regex pass (catches anything Presidio missed or if unavailable)
    working, regex_hits = _apply_regex_redaction(working)
    detected.update(regex_hits)

    return RedactionResult(
        text=working,
        redacted=bool(detected) or working != text,
        entities_detected=sorted(detected),
    )
