"""
Ingestion source abstraction.

Every way of getting a video onto local disk (upload, YouTube, and any future
source such as Vimeo or a direct URL) implements this interface. The rest of
the pipeline (metadata extraction, VideoAsset creation) is written against
this interface only, so adding a new source later does not require touching
anything downstream.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class IngestedFile:
    """Result of successfully obtaining a video file on local disk."""

    local_path: Path
    original_filename: str
    source_reference: str


class IngestionSource(ABC):
    """Abstract base for anything that can produce a local video file."""

    @abstractmethod
    def validate(self, reference: str) -> None:
        """Raise an IngestionError subclass if `reference` is not acceptable."""

    @abstractmethod
    def fetch(self, reference: str, destination_dir: Path) -> IngestedFile:
        """Obtain the video and place it under `destination_dir`."""
