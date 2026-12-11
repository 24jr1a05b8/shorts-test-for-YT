from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_llm_provider
from app.core.config import settings
from app.core.logging import get_logger
from app.db import get_session
from app.models.candidate import CandidateDetectionRun
from app.pipeline.candidates.errors import (
    CandidateDetectionError,
    EmptyTranscriptError,
    TranscriptNotCompleteError,
    TranscriptNotFoundError,
)
from app.pipeline.candidates.llm_detector import LLMCandidateDetector
from app.pipeline.candidates.service import CandidateDetectionService
from app.schemas.candidate import CandidateDetectionRunResponse

router = APIRouter(prefix="/api/videos", tags=["candidates"])
logger = get_logger(__name__)


@router.post("/{video_id}/candidates", response_model=CandidateDetectionRunResponse)
def detect_candidates(
    video_id: str,
    session: Session = Depends(get_session),
    llm_provider=Depends(get_llm_provider),
):
    """
    Synchronous candidate detection endpoint, matching the Phase 2
    transcribe endpoint's no-job-queue decision. Requires transcription to
    already be COMPLETE for this video — call
    POST /api/videos/{video_id}/transcribe first.

    If CLIPMINER_LLM_PROVIDER isn't configured, `get_llm_provider()` raises
    `LLMConfigurationError` during dependency resolution; the app-level
    handler in main.py (`@app.exception_handler(LLMError)`) turns that into
    a clean 503 rather than a raw traceback.
    """
    detector = LLMCandidateDetector(
        provider=llm_provider,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
    )
    service = CandidateDetectionService(session=session, detector=detector)

    try:
        run = service.detect_candidates(video_id)
    except TranscriptNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (TranscriptNotCompleteError, EmptyTranscriptError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except CandidateDetectionError as exc:
        # Safety net — detect_candidates() catches CandidateDetectionError
        # internally and persists a FAILED run instead of raising it, but
        # kept here so nothing ever leaks past this endpoint unhandled.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc

    return CandidateDetectionRunResponse.model_validate(run)


@router.get("/{video_id}/candidates", response_model=CandidateDetectionRunResponse)
def get_candidates(video_id: str, session: Session = Depends(get_session)):
    run = (
        session.query(CandidateDetectionRun)
        .filter(CandidateDetectionRun.video_asset_id == video_id)
        .one_or_none()
    )
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "not_found",
                "message": f"No candidate detection run for video '{video_id}'. Has it been run yet?",
            },
        )
    return CandidateDetectionRunResponse.model_validate(run)
