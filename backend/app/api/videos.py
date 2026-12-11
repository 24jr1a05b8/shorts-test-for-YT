from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_storage
from app.core.config import settings
from app.core.logging import get_logger
from app.db import get_session
from app.models.video_asset import AssetStatus, VideoAsset
from app.pipeline.ingestion.service import IngestionService
from app.schemas.video import VideoAssetResponse, YouTubeIngestRequest
from app.storage.base import StorageBackend

router = APIRouter(prefix="/api/videos", tags=["videos"])
logger = get_logger(__name__)


def _response_status_for(asset: VideoAsset) -> int:
    if asset.status == AssetStatus.FAILED:
        # Client errors (bad input) vs. server-side failures are both surfaced
        # as 422 here since Phase 1 has a single synchronous ingest call;
        # the error_code field lets the client distinguish the reason.
        return status.HTTP_422_UNPROCESSABLE_ENTITY
    return status.HTTP_201_CREATED


@router.post("/upload", response_model=VideoAssetResponse, status_code=status.HTTP_201_CREATED)
async def upload_video(
    file: UploadFile,
    storage: StorageBackend = Depends(get_storage),
    session: Session = Depends(get_session),
):
    suffix = Path(file.filename or "").suffix.lower()

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = Path(tmp.name)
            total_written = 0
            while chunk := await file.read(1024 * 1024):
                total_written += len(chunk)
                if total_written > settings.max_upload_size_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail={
                            "error_code": "file_too_large",
                            "message": (
                                f"File exceeds the maximum allowed size of "
                                f"{settings.max_upload_size_bytes} bytes."
                            ),
                        },
                    )
                tmp.write(chunk)

        service = IngestionService(storage=storage, session=session)
        asset = service.ingest_upload(
            temp_file_path=str(tmp_path), original_filename=file.filename or "upload"
        )
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    response = VideoAssetResponse.model_validate(asset)
    status_code = _response_status_for(asset)
    if status_code != status.HTTP_201_CREATED:
        raise HTTPException(
            status_code=status_code,
            detail={"error_code": asset.error_code, "message": asset.error_message,
                    "asset": response.model_dump(mode="json")},
        )
    return response


@router.post("/youtube", response_model=VideoAssetResponse, status_code=status.HTTP_201_CREATED)
def ingest_youtube_video(
    payload: YouTubeIngestRequest,
    storage: StorageBackend = Depends(get_storage),
    session: Session = Depends(get_session),
):
    service = IngestionService(storage=storage, session=session)
    asset = service.ingest_youtube(url=payload.url, rights_confirmed=payload.rights_confirmed)

    response = VideoAssetResponse.model_validate(asset)
    status_code = _response_status_for(asset)
    if status_code != status.HTTP_201_CREATED:
        raise HTTPException(
            status_code=status_code,
            detail={"error_code": asset.error_code, "message": asset.error_message,
                    "asset": response.model_dump(mode="json")},
        )
    return response


@router.get("", response_model=list[VideoAssetResponse])
def list_videos(session: Session = Depends(get_session)):
    assets = (
        session.query(VideoAsset)
        .order_by(VideoAsset.created_at.desc(), VideoAsset.id.desc())
        .all()
    )
    return [VideoAssetResponse.model_validate(asset) for asset in assets]


@router.get("/{video_id}", response_model=VideoAssetResponse)
def get_video(video_id: str, session: Session = Depends(get_session)):
    asset = session.get(VideoAsset, video_id)
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "not_found", "message": f"No video asset with id '{video_id}'."},
        )
    return VideoAssetResponse.model_validate(asset)
