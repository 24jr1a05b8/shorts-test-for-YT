"""
Transcript — the normalized output of Phase 2 (transcription).

This is the single output type that Phase 3 (candidate detection) will
consume. Its schema is deliberately implementation-agnostic: nothing here
references faster-whisper, ffmpeg, or any audio file path, so downstream
code can depend on `Transcript` / `TranscriptSegment` without knowing how
the words got there (see docs/architecture.md).
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class TranscriptStatus(str, enum.Enum):
    PENDING = "pending"        # created, transcription not yet started
    PROCESSING = "processing"  # audio extraction / whisper in progress
    COMPLETE = "complete"      # segments persisted successfully
    NO_AUDIO = "no_audio"      # source video has no audio track — valid, not an error
    FAILED = "failed"


class Transcript(Base):
    __tablename__ = "transcripts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    video_asset_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("video_assets.id"), nullable=False, unique=True, index=True
    )

    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    status: Mapped[TranscriptStatus] = mapped_column(
        Enum(TranscriptStatus), nullable=False, default=TranscriptStatus.PENDING
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    # --- Backend/reproducibility metadata (Phase 2 requirement: record what
    # produced this transcript so results are reproducible and comparable). ---
    model_size: Mapped[str | None] = mapped_column(String(32), nullable=True)
    device: Mapped[str | None] = mapped_column(String(16), nullable=True)
    compute_type: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # --- Performance measurement (Phase 2 requirement 10). ---
    transcription_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    realtime_factor: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    segments: Mapped[list["TranscriptSegment"]] = relationship(
        back_populates="transcript",
        cascade="all, delete-orphan",
        order_by="TranscriptSegment.sequence",
    )

    def mark_failed(self, code: str, message: str) -> None:
        self.status = TranscriptStatus.FAILED
        self.error_code = code
        self.error_message = message


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    transcript_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("transcripts.id"), nullable=False, index=True
    )

    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)

    # --- Reserved for future phases. Nullable and unused in Phase 2 so the
    # schema doesn't need another migration when speaker diarization and
    # word-level timestamps land later; no diarization logic runs yet. ---
    speaker_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    words_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    transcript: Mapped["Transcript"] = relationship(back_populates="segments")
