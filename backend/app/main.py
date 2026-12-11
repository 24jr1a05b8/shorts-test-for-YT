from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.candidates import router as candidates_router
from app.api.creation import router as creation_router
from app.api.transcripts import router as transcripts_router
from app.api.videos import router as videos_router
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db import init_db
from app.pipeline.llm.errors import LLMError
from app.pipeline.narration.errors import NarrationProviderConfigurationError
from app.pipeline.visuals.errors import VisualProviderConfigurationError

configure_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_storage_dirs()
    init_db()
    logger.info("ClipMiner API started. Database initialized.")
    yield


app = FastAPI(
    title="ClipMiner API",
    description=(
        "AI short-form content automation platform — Phase 1 (ingestion) + "
        "Phase 2 (transcription) + Phase 3 (candidate detection) + "
        "A1-A6 (autonomous creation through composition specification)."
    ),
    version="0.5.0",
    lifespan=lifespan,
)

app.include_router(videos_router)
app.include_router(transcripts_router)
app.include_router(candidates_router)
app.include_router(creation_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.exception_handler(LLMError)
async def llm_error_handler(request: Request, exc: LLMError) -> JSONResponse:
    """
    Handles LLMError raised while resolving the `get_llm_provider` FastAPI
    dependency (app/api/deps.py) — e.g. CLIPMINER_LLM_PROVIDER unset. Kept
    as an app-level handler (rather than a try/except in the endpoint) so
    the dependency itself stays a plain, override-able `Depends()` for
    tests, while still never leaking a raw exception to the client.
    """
    return JSONResponse(
        status_code=503,
        content={"error_code": exc.code, "message": exc.message},
    )


@app.exception_handler(VisualProviderConfigurationError)
async def visual_provider_configuration_handler(
    request: Request, exc: VisualProviderConfigurationError
) -> JSONResponse:
    """
    Handles a missing visual provider raised while resolving the
    `get_visual_asset_provider` FastAPI dependency (A4) — mirrors the
    `LLMError` handler above, so an unconfigured provider is a clean 503
    rather than a raw traceback.
    """
    return JSONResponse(
        status_code=503,
        content={"error_code": exc.code, "message": exc.message},
    )


@app.exception_handler(NarrationProviderConfigurationError)
async def narration_provider_configuration_handler(
    request: Request, exc: NarrationProviderConfigurationError
) -> JSONResponse:
    """Maps a missing narration provider (A5) to a clean 503, like `LLMError`
    and `VisualProviderConfigurationError` above."""
    return JSONResponse(
        status_code=503,
        content={"error_code": exc.code, "message": exc.message},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Catch-all so an unexpected internal error never leaks a raw stack trace
    to the client (Rule 3 / Phase 1 requirement H). The full exception is
    still logged server-side for debugging.
    """
    logger.exception("Unhandled exception while processing %s %s", request.method, request.url)
    return JSONResponse(
        status_code=500,
        content={
            "error_code": "internal_error",
            "message": "An unexpected error occurred. Please try again or contact support.",
        },
    )


frontend_dir = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
