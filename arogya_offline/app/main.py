"""FastAPI application entrypoint for Arogya Offline v1."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os

os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
os.environ.setdefault("KMP_BLOCKTIME", "0")

import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded

from app.api.dependencies import get_client_ip
from app.api.rate_limiter import limiter
from app.api.routes_auth import router as auth_router
from app.api.routes_chat import router as chat_router
from app.api.routes_clinician import router as clinician_router
from app.api.routes_guardian import router as guardian_router
from app.api.routes_pages import router as pages_router
from app.api.routes_sessions import router as sessions_router
from app.api.routes_voice import router as voice_router
from app.config import settings
from app.db.sqlite_store import init_db, record_audit_log
from app.db.vector_memory import local_embedder
from app.llm.local_engine import local_llm
from app.stt.whisper_engine import local_stt
from app.tts.svara_engine import local_tts


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize SQLite WAL storage and pre-warm local Qwen3-4B, Whisper, and Svara-TTS."""
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    init_db()
    if os.getenv("AROGYA_SKIP_EMBED_WARMUP", "0") != "1":
        local_embedder.warmup()
    if os.getenv("AROGYA_SKIP_LLM_WARMUP", "0") != "1":
        local_llm.warmup()
    if os.getenv("AROGYA_SKIP_STT_WARMUP", "0") != "1":
        local_stt.warmup()
    if os.getenv("AROGYA_SKIP_TTS_WARMUP", "0") != "1":
        local_tts.warmup()
    yield


app = FastAPI(title="Arogya Offline • Indian-English Companion", lifespan=lifespan)
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    record_audit_log(
        action="rate_limit_exceeded",
        target_type="endpoint",
        target_id=str(request.url.path),
        status="limited_429",
        detail=f"Rate limit exceeded on {request.url.path}",
        ip_address=get_client_ip(request),
    )
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please slow down and try again shortly."},
    )


@app.exception_handler(Exception)
async def safe_unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": "Unexpected server error. Please try again."},
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_stale_shell_cache(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path in {"/", "/login", "/analytics", "/monitor", "/clinician", "/sw.js", "/manifest.json"} or path.endswith((".js", ".html")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=str(settings.static_dir)), name="static")

app.include_router(pages_router)
app.include_router(auth_router)
app.include_router(sessions_router)
app.include_router(chat_router)
app.include_router(voice_router)
app.include_router(guardian_router)
app.include_router(clinician_router)


@app.get("/health")
@app.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "service": "Arogya Offline v1 (Indian English)",
        "offline_only": settings.offline_only,
        "visualizer_max_fps": settings.visualizer_max_fps,
        "database": "sqlite_wal",
        "vector_memory": local_embedder.status(),
        "llm": local_llm.status(),
        "stt": local_stt.status(),
        "tts": local_tts.status(),
        "timestamp": time.time(),
    }
