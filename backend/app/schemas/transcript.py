from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.transcript import TranscriptStatus


class TranscribeRequest(BaseModel):
    language: str | None = Field(
        default=None,
        description="Force a language (ISO 639-1, e.g. 'en'). Omit to auto-detect.",
    )


class TranscriptSegmentResponse(BaseModel):
    id: str
    start_time: float
    end_time: float
    text: str
    sequence: int

    model_config = {"from_attributes": True}


class TranscriptResponse(BaseModel):
    id: str
    video_asset_id: str
    language: str | None
    duration_seconds: float | None
    status: TranscriptStatus
    model_size: str | None
    device: str | None
    compute_type: str | None
    transcription_seconds: float | None
    realtime_factor: float | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    segments: list[TranscriptSegmentResponse] = []

    model_config = {"from_attributes": True}
