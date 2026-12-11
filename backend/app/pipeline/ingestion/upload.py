"""
Local upload ingestion source.

Handles files the user has already placed on disk (e.g. via a FastAPI
UploadFile that the API layer has streamed to a temp path). This source has
no external dependency and is the guaranteed-reliable fallback path if
YouTube ingestion ever breaks (Phase 0 decision, Section 1).
"""
from __future__ import annotations

from pathlib import Path

from app.core.config import settings
from app.pipeline.ingestion.base import IngestedFile, IngestionSource
from app.pipeline.ingestion.errors import (
    FileNotFoundOrUnreadableError,
    FileTooLargeError,
    UnsupportedFormatError,
)


class LocalUploadSource(IngestionSource):
    def validate(self, reference: str) -> None:
        """`reference` is expected to be a path to a file already on disk
        (e.g. a temp file written by the API layer from the request body)."""
        path = Path(reference)

        if path.suffix.lower() not in settings.allowed_video_extensions:
            raise UnsupportedFormatError(
                f"Unsupported file extension '{path.suffix}'. "
                f"Supported: {', '.join(settings.allowed_video_extensions)}"
            )

        if not path.exists() or not path.is_file():
            raise FileNotFoundOrUnreadableError(f"Uploaded file not found at {path}")

        size = path.stat().st_size
        if size <= 0:
            raise FileNotFoundOrUnreadableError("Uploaded file is empty.")
        if size > settings.max_upload_size_bytes:
            raise FileTooLargeError(
                f"File size {size} bytes exceeds the maximum allowed "
                f"{settings.max_upload_size_bytes} bytes."
            )

    def fetch(self, reference: str, destination_dir: Path) -> IngestedFile:
        """For uploads, `fetch` just confirms the file is where we expect it —
        the actual disk write already happened when the API layer streamed
        the request body. We do not duplicate large files here."""
        path = Path(reference)
        self.validate(reference)
        return IngestedFile(
            local_path=path,
            original_filename=path.name,
            source_reference=path.name,
        )
