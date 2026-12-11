from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.video_asset import AssetStatus, SourceType


class YouTubeIngestRequest(BaseModel):
    url: str = Field(..., description="A YouTube video URL.")
    rights_confirmed: bool = Field(
        ...,
        description=(
            "Must be true to confirm the submitter has the rights to process "
            "this externally hosted content."
        ),
    )


class VideoAssetResponse(BaseModel):
    id: str
    source_type: SourceType
    source_reference: str
    original_filename: str | None
    duration_seconds: float | None
    width: int | None
    height: int | None
    fps: float | None
    video_codec: str | None
    has_audio: bool | None
    file_size_bytes: int | None
    status: AssetStatus
    error_code: str | None
    error_message: str | None
    rights_confirmed: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ErrorResponse(BaseModel):
    error_code: str
    message: str
