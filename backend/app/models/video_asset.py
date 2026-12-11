"""
VideoAsset — the normalized representation of an ingested video.

This is the single output type of Phase 1 that every later phase
(transcription, candidate detection, ...) will consume. Its schema is kept
intentionally small and stable; see docs/architecture.md for the full
pipeline data flow.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Enum, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class SourceType(str, enum.Enum):
    UPLOAD = "upload"
    YOUTUBE = "youtube"


class AssetStatus(str, enum.Enum):
    PENDING = "pending"          # created, not yet processed
    DOWNLOADING = "downloading"  # youtube download in progress
    PROCESSING = "processing"    # metadata extraction in progress
    READY = "ready"              # ingestion complete, ready for Phase 2
    FAILED = "failed"


class VideoAsset(Base):
    __tablename__ = "video_assets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    source_type: Mapped[SourceType] = mapped_column(Enum(SourceType), nullable=False)
    # For UPLOAD: original filename. For YOUTUBE: the submitted URL.
    source_reference: Mapped[str] = mapped_column(String(2048), nullable=False)

    # Storage-relative path (see app/storage). Null until the file is actually on disk.
    local_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    original_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)

    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    video_codec: Mapped[str | None] = mapped_column(String(64), nullable=True)
    has_audio: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[AssetStatus] = mapped_column(
        Enum(AssetStatus), nullable=False, default=AssetStatus.PENDING
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    rights_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def mark_failed(self, code: str, message: str) -> None:
        self.status = AssetStatus.FAILED
        self.error_code = code
        self.error_message = message
