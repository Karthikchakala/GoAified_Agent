"""Swappable voice providers (STT + TTS) and natural-speech text sanitizer.

Defaults:
- STT_PROVIDER=groq  (whisper-large-v3-turbo via Groq API)
  Optional fallback: STT_PROVIDER=faster_whisper (local, if `faster-whisper` installed)
- TTS_PROVIDER=edge  (edge-tts, no API key required, default voice en-IN-NeerjaNeural)
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import re
import tempfile
from typing import Optional

from app.config import Settings, get_settings, is_real_api_key
from app.providers.llm_provider import MissingAPIKeyError

logger = logging.getLogger("deskline.providers.voice")


def sanitize_for_tts(text: str) -> str:
    """Strip markdown symbols, source citations, and noisy punctuation for natural speech."""
    if not text:
        return ""

    cleaned = text

    # Remove fenced code blocks entirely (replace with short spoken cue)
    cleaned = re.sub(r"```[\s\S]*?```", " See the screen for the full snippet. ", cleaned)

    # Remove inline source citations like [Source: leave_policy.md — Section: Carry-Forward Rules]
    cleaned = re.sub(r"\[Source:[^\]]*\]", "", cleaned, flags=re.IGNORECASE)

    # Remove markdown links: [label](url) -> label
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)

    # Remove bare URLs
    cleaned = re.sub(r"https?://\S+", "", cleaned)

    # Remove markdown headings, horizontal rules, blockquotes
    cleaned = re.sub(r"^\s{0,3}#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*[-*_]{3,}\s*$", " ", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*>\s*", "", cleaned, flags=re.MULTILINE)

    # Convert markdown table pipes/separators into natural pauses
    cleaned = re.sub(r"^\s*\|[\s:\-|]+\|\s*$", "", cleaned, flags=re.MULTILINE)
    cleaned = cleaned.replace("|", ", ")

    # Remove list bullets & checkbox symbols
    cleaned = re.sub(r"^\s*[-*•+]\s+", "", cleaned, flags=re.MULTILINE)

    # Strip bold/italic/strikethrough/inline code delimiters
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"__([^_]+)__", r"\1", cleaned)
    cleaned = re.sub(r"\*([^*]+)\*", r"\1", cleaned)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = cleaned.replace("~~", "")

    # Make policy filenames less robotic if still mentioned
    cleaned = re.sub(r"([a-z0-9]+)_([a-z0-9_]+)\.md", lambda m: m.group(0).replace("_", " ").replace(".md", ""), cleaned, flags=re.IGNORECASE)

    # Replace em-dash / symbols with gentle speech pauses
    cleaned = cleaned.replace("—", ", ").replace("–", " to ")
    cleaned = re.sub(r"[#*~^]+", "", cleaned)

    # Collapse redundant punctuation & whitespace
    cleaned = re.sub(r",\s*,+", ", ", cleaned)
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"\n+", ". ", cleaned)
    cleaned = re.sub(r"\.\s*\.", ".", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

    # Keep spoken response reasonably crisp
    if len(cleaned) > 1200:
        truncated = cleaned[:1200]
        last_period = truncated.rfind(".")
        if last_period > 400:
            cleaned = truncated[: last_period + 1] + " Full details are shown on screen."
        else:
            cleaned = truncated.rstrip() + "... Full details are shown on screen."

    return cleaned


async def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "recording.webm",
    settings: Optional[Settings] = None,
) -> tuple[str, str]:
    """Transcribe raw audio bytes and return (transcript, provider_label)."""
    cfg = settings or get_settings()
    provider = cfg.stt_provider.strip().lower()

    if not audio_bytes:
        raise ValueError("Empty audio payload received.")

    if provider == "groq":
        if not is_real_api_key(cfg.groq_api_key):
            raise MissingAPIKeyError("GROQ_API_KEY", "groq-stt")

        from groq import Groq

        safe_filename = filename if "." in filename else f"{filename}.webm"

        def _call_groq() -> str:
            client = Groq(api_key=cfg.groq_api_key)
            file_obj = io.BytesIO(audio_bytes)
            file_obj.name = safe_filename
            transcription = client.audio.transcriptions.create(
                file=(safe_filename, file_obj.read()),
                model=cfg.stt_model,
                response_format="json",
                temperature=0.0,
            )
            return (transcription.text or "").strip()

        transcript = await asyncio.to_thread(_call_groq)
        return transcript, f"groq:{cfg.stt_model}"

    if provider == "faster_whisper":
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "STT_PROVIDER=faster_whisper requires the optional `faster-whisper` package. "
                "Install it or switch STT_PROVIDER=groq in `.env`."
            ) from exc

        suffix = os.path.splitext(filename)[1] or ".webm"

        def _call_local_whisper() -> str:
            model_name = cfg.stt_model if cfg.stt_model != "whisper-large-v3-turbo" else "base"
            model = WhisperModel(model_name, device="cpu", compute_type="int8")
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name
            try:
                segments, _ = model.transcribe(tmp_path, vad_filter=True)
                return " ".join(seg.text.strip() for seg in segments).strip()
            finally:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        transcript = await asyncio.to_thread(_call_local_whisper)
        return transcript, f"faster_whisper:{cfg.stt_model}"

    raise ValueError(
        f"Unsupported STT_PROVIDER '{provider}'. Expected one of: groq, faster_whisper."
    )


async def synthesize_speech_base64(
    text: str,
    settings: Optional[Settings] = None,
) -> tuple[Optional[str], str, str, Optional[str]]:
    """Synthesize speech MP3 from text.

    Returns (audio_base64, mime_type, provider_label, error_message).
    """
    cfg = settings or get_settings()
    provider = cfg.tts_provider.strip().lower()
    spoken_text = sanitize_for_tts(text)

    if not spoken_text:
        return None, "audio/mpeg", provider, "No speakable text after sanitization."

    if provider == "edge":
        try:
            import edge_tts

            communicate = edge_tts.Communicate(text=spoken_text, voice=cfg.tts_voice)
            chunks: list[bytes] = []
            async for message in communicate.stream():
                if message["type"] == "audio":
                    chunks.append(message["data"])
            audio_bytes = b"".join(chunks)
            if not audio_bytes:
                return None, "audio/mpeg", f"edge:{cfg.tts_voice}", "edge-tts returned empty audio."
            return (
                base64.b64encode(audio_bytes).decode("ascii"),
                "audio/mpeg",
                f"edge:{cfg.tts_voice}",
                None,
            )
        except Exception as exc:
            logger.warning("edge-tts synthesis failed: %s", exc)
            return None, "audio/mpeg", f"edge:{cfg.tts_voice}", str(exc)

    return (
        None,
        "audio/mpeg",
        provider,
        f"Unsupported TTS_PROVIDER '{provider}'. Currently supported: edge.",
    )
