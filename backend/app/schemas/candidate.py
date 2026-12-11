from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models.candidate import CandidateRunStatus


class CandidateMomentResponse(BaseModel):
    id: str
    sequence: int
    start_time: float
    end_time: float
    title: str
    transcript_excerpt: str
    reason: str
    confidence: float | None

    model_config = {"from_attributes": True}


class CandidateDetectionRunResponse(BaseModel):
    id: str
    video_asset_id: str
    transcript_id: str
    status: CandidateRunStatus
    llm_provider: str | None
    llm_model: str | None
    candidate_count: int | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    candidates: list[CandidateMomentResponse] = []

    model_config = {"from_attributes": True}
