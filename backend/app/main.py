"""FastAPI server for Deskline — HR & IT Helpdesk AI Agent (API + Web UI)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.agent.graph import run_deskline_agent
from app.config import get_settings
from app.db import get_rag_stats
from app.guardrails.pii import redact_pii
from app.mcp_client.client import check_mcp_health, fetch_tickets_via_mcp
from app.providers.llm_provider import MissingAPIKeyError
from app.providers.voice_provider import (
    sanitize_for_tts,
    synthesize_speech_base64,
    transcribe_audio,
)
from app.schemas import (
    AgentResponse,
    ChatHistoryItem,
    ChatRequest,
    SystemStatusResponse,
    TicketItem,
    VoiceResponse,
)

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("deskline.api")

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Deskline — HR & IT Helpdesk AI Agent",
    version="1.0.0",
    description="Production-grade HR & IT Helpdesk Agent with LangGraph guardrails, pgvector RAG, FastMCP Postgres tools, and voice parity.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "deskline-app"}


@app.get("/api/status", response_model=SystemStatusResponse)
async def system_status() -> SystemStatusResponse:
    cfg = get_settings()
    rag_docs, rag_chunks = get_rag_stats()
    mcp_ok, mcp_tools = await check_mcp_health()

    _, llm_ok = cfg.active_llm_key_info()
    _, stt_ok = cfg.active_stt_key_info()
    _, emb_ok = cfg.active_embedding_key_info()

    return SystemStatusResponse(
        status="ok",
        llm_provider=cfg.llm_provider,
        llm_model=cfg.llm_model,
        guardrail_model=cfg.guardrail_model,
        embedding_provider=cfg.embedding_provider,
        embedding_model=cfg.embedding_model,
        stt_provider=cfg.stt_provider,
        stt_model=cfg.stt_model,
        tts_provider=cfg.tts_provider,
        tts_voice=cfg.tts_voice,
        rag_docs_count=rag_docs,
        rag_chunks_count=rag_chunks,
        mcp_connected=mcp_ok,
        mcp_tools=mcp_tools,
        guardrails_active=True,
        configured_keys={
            "llm": llm_ok,
            "stt": stt_ok,
            "tts": True,  # edge-tts requires no key
            "embeddings": emb_ok,
        },
        missing_keys=cfg.missing_keys(),
    )


@app.get("/api/tickets", response_model=list[TicketItem])
async def list_tickets(
    employee_id: Optional[str] = Query(default=None),
    limit: int = Query(default=15, ge=1, le=50),
) -> list[TicketItem]:
    rows = await fetch_tickets_via_mcp(employee_id=employee_id, limit=limit)
    return [TicketItem(**row) for row in rows if "ticket_id" in row]


@app.post("/api/chat", response_model=AgentResponse)
async def chat(request: ChatRequest) -> AgentResponse:
    """Text chat endpoint routed strictly through the LangGraph guardrail pipeline."""
    return await run_deskline_agent(
        user_message=request.message,
        history=request.history,
        employee_id=request.employee_id,
    )


_ALLOWED_AUDIO_EXTENSIONS = {
    ".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".opus", ".wav", ".webm",
}
_ALLOWED_AUDIO_MIME_PREFIXES = ("audio/", "video/webm", "video/mp4", "application/ogg", "application/octet-stream")


@app.post("/api/voice", response_model=VoiceResponse)
async def voice(
    audio: UploadFile = File(...),
    history_json: Optional[str] = Form(default=None),
    employee_id: Optional[str] = Form(default=None),
) -> VoiceResponse:
    """Voice endpoint with full guardrail & tool parity.

    Pipeline:
        Audio -> STT (Groq Whisper / faster-whisper)
              -> SAME LangGraph Agent + Guardrails (input -> router <-> tools -> output)
              -> TTS Sanitizer (strips markdown & verbose citation brackets)
              -> edge-tts MP3 -> base64 JSON response
    """
    cfg = get_settings()
    filename = (audio.filename or "recording.webm").strip()
    ext = Path(filename).suffix.lower()
    content_type = (audio.content_type or "").lower().split(";")[0].strip()

    if ext and ext not in _ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported audio format '{ext}'. Supported types: webm, wav, mp3, m4a, ogg, opus, flac, mp4.",
        )
    if content_type and not content_type.startswith(_ALLOWED_AUDIO_MIME_PREFIXES):
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported media type '{content_type}'. Please upload an audio recording.",
        )

    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio file exceeds 25 MB limit.")

    history: list[ChatHistoryItem] = []
    if history_json:
        try:
            raw_hist = json.loads(history_json)
            if isinstance(raw_hist, list):
                history = [ChatHistoryItem(**item) for item in raw_hist]
        except Exception:
            logger.warning("Ignored malformed history_json on /api/voice")

    # 1. Speech-to-Text
    try:
        raw_transcript, stt_label = await transcribe_audio(
            audio_bytes=audio_bytes,
            filename=filename,
            settings=cfg,
        )
    except MissingAPIKeyError as exc:
        return VoiceResponse(
            transcript="",
            answer=(
                f"Voice transcription requires `{exc.env_var}` in your `.env` file "
                f"(currently set to `STT_PROVIDER={cfg.stt_provider}`). Add your key and restart, "
                "or switch `STT_PROVIDER=faster_whisper` for local transcription."
            ),
            guardrail_status="passed",
            missing_key=exc.env_var,
            stt_provider=cfg.stt_provider,
            tts_provider=cfg.tts_provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        err_text = str(exc).lower()
        logger.error("STT failed: %s", exc)
        if (
            "could not process file" in err_text
            or "valid media file" in err_text
            or "invalid_request_error" in err_text
            or "file must be one of" in err_text
        ):
            raise HTTPException(
                status_code=400,
                detail="Could not process the uploaded audio file. Please send a valid audio recording (webm, wav, mp3, m4a, or ogg).",
            )
        return JSONResponse(
            status_code=502,
            content={"detail": "Speech-to-text service failed temporarily. Please try again."},
        )

    if not raw_transcript.strip():
        return VoiceResponse(
            transcript="",
            answer="I didn't catch any speech in that recording. Please try speaking a little closer to your microphone.",
            guardrail_status="passed",
            stt_provider=stt_label,
            tts_provider=cfg.tts_provider,
        )

    # 2. Run the EXACT SAME LangGraph Agent + Guardrails pipeline
    agent_result = await run_deskline_agent(
        user_message=raw_transcript,
        history=history,
        employee_id=employee_id,
    )

    # Never echo raw PII back in the transcript field
    safe_transcript = redact_pii(raw_transcript).text

    # 3. Sanitize answer & synthesize speech MP3 via edge-tts
    tts_text = sanitize_for_tts(agent_result.answer)
    audio_b64, mime_type, tts_label, tts_error = await synthesize_speech_base64(
        agent_result.answer, settings=cfg
    )

    return VoiceResponse(
        **agent_result.model_dump(),
        transcript=safe_transcript,
        tts_text=tts_text,
        audio_base64=audio_b64,
        audio_mime_type=mime_type,
        stt_provider=stt_label,
        tts_provider=tts_label,
        tts_error=tts_error,
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="UI assets not found.")
    return FileResponse(
        str(index_path),
        headers={"Cache-Control": "no-cache, must-revalidate", "Pragma": "no-cache"},
    )
