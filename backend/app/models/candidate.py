"""
CandidateMoment / CandidateDetectionRun — the normalized output of Phase 3
(candidate detection).

Mirrors the Transcript/TranscriptSegment shape from Phase 2
(app/models/transcript.py): a parent "run" record carries status and
reproducibility metadata, and holds an ordered list of child moments. This
is the last structured type before Phase 4 (scoring/ranking) — nothing here
references the LLM provider, FFmpeg, or file paths.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class CandidateRunStatus(str, enum.Enum):
    PENDING = "pending"        # created, detection not yet started
    PROCESSING = "processing"  # LLM call in progress
    COMPLETE = "complete"      # candidates persisted successfully (possibly zero)
    FAILED = "failed"


class CandidateDetectionRun(Base):
    __tablename__ = "candidate_detection_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    video_asset_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("video_assets.id"), nullable=False, unique=True, index=True
    )
    transcript_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("transcripts.id"), nullable=False, index=True
    )

    status: Mapped[CandidateRunStatus] = mapped_column(
        Enum(CandidateRunStatus), nullable=False, default=CandidateRunStatus.PENDING
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    # --- Reproducibility metadata, same rationale as Transcript.model_size/device. ---
    llm_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    candidate_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    candidates: Mapped[list["CandidateMoment"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="CandidateMoment.sequence",
    )

    def mark_failed(self, code: str, message: str) -> None:
        self.status = CandidateRunStatus.FAILED
        self.error_code = code
        self.error_message = message


class CandidateMoment(Base):
    __tablename__ = "candidate_moments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("candidate_detection_runs.id"), nullable=False, index=True
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, nullable=False)

    title: Mapped[str] = mapped_column(String(256), nullable=False)
    # Derived deterministically from the real Transcript segments overlapping
    # [start_time, end_time] at normalization time — not trusted verbatim
    # from the LLM. See pipeline/candidates/normalize.py.
    transcript_excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    run: Mapped["CandidateDetectionRun"] = relationship(back_populates="candidates")
