from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_storage, get_transcription_backend
from app.core.logging import get_logger
from app.db import get_session
from app.models.transcript import Transcript
from app.pipeline.transcription.backend import TranscriptionBackend
from app.pipeline.transcription.errors import (
    TranscriptionError,
    VideoAssetNotFoundError,
    VideoAssetNotReadyError,
)
from app.pipeline.transcription.service import TranscriptionService
from app.schemas.transcript import TranscribeRequest, TranscriptResponse
from app.storage.base import StorageBackend

router = APIRouter(prefix="/api/videos", tags=["transcripts"])
logger = get_logger(__name__)


@router.post("/{video_id}/transcribe", response_model=TranscriptResponse)
def transcribe_video(
    video_id: str,
    payload: TranscribeRequest = Body(default_factory=TranscribeRequest),
    storage: StorageBackend = Depends(get_storage),
    session: Session = Depends(get_session),
    backend: TranscriptionBackend = Depends(get_transcription_backend),
):
    """
    Synchronous transcription endpoint (Phase 2 decision: no job queue yet).

    Known limitation: this call blocks for the duration of the transcription
    (~ video_duration * realtime_factor on CPU with the configured model —
    see the Phase 2 completion report for measured figures). For long videos
    this may exceed typical HTTP client/proxy timeouts; if that becomes a
    practical problem, introduce a background-job endpoint here without
    changing TranscriptionService or its callers.
    """
    service = TranscriptionService(storage=storage, session=session, backend=backend)
    try:
        transcript = service.transcribe_video(video_id, language=payload.language)
    except VideoAssetNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except VideoAssetNotReadyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except TranscriptionError as exc:
        # Shouldn't normally reach here — transcribe_video catches
        # TranscriptionError internally and persists a FAILED transcript —
        # but kept as a safety net so no raw backend exception ever leaks.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc

    return TranscriptResponse.model_validate(transcript)


@router.get("/{video_id}/transcript", response_model=TranscriptResponse)
def get_transcript(video_id: str, session: Session = Depends(get_session)):
    transcript = (
        session.query(Transcript).filter(Transcript.video_asset_id == video_id).one_or_none()
    )
    if transcript is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "not_found",
                "message": f"No transcript for video '{video_id}'. Has it been transcribed yet?",
            },
        )
    return TranscriptResponse.model_validate(transcript)
