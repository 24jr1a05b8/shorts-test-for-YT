"""
Ingestion orchestration service.

Ties together an IngestionSource, the storage backend, metadata extraction,
and the VideoAsset model. This is the single entry point the API layer (and
the dev CLI script) should call — it never needs to know whether a video
came from an upload or YouTube, or whether storage is local disk or S3.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.video_asset import AssetStatus, SourceType, VideoAsset
from app.pipeline.ingestion.base import IngestionSource
from app.pipeline.ingestion.errors import IngestionError
from app.pipeline.ingestion.metadata import extract_metadata
from app.pipeline.ingestion.upload import LocalUploadSource
from app.pipeline.ingestion.youtube import YouTubeSource
from app.storage.base import StorageBackend

logger = get_logger(__name__)


class IngestionService:
    def __init__(self, storage: StorageBackend, session: Session):
        self.storage = storage
        self.session = session

    def _get_source(self, source_type: SourceType, rights_confirmed: bool) -> IngestionSource:
        if source_type == SourceType.UPLOAD:
            return LocalUploadSource()
        if source_type == SourceType.YOUTUBE:
            return YouTubeSource(rights_confirmed=rights_confirmed)
        raise ValueError(f"Unknown source type: {source_type}")

    def ingest_upload(self, temp_file_path: str, original_filename: str) -> VideoAsset:
        """
        Ingest a video that has already been streamed to a temporary local
        path by the API layer.
        """
        asset = VideoAsset(
            source_type=SourceType.UPLOAD,
            source_reference=original_filename,
            original_filename=original_filename,
            status=AssetStatus.PROCESSING,
            rights_confirmed=True,  # user's own upload — no external rights question
        )
        self.session.add(asset)
        self.session.flush()  # assign an id without committing yet

        try:
            source = self._get_source(SourceType.UPLOAD, rights_confirmed=True)
            source.validate(temp_file_path)
            ingested = source.fetch(temp_file_path, destination_dir=Path("."))

            stored_relative_path = self.storage.save_file(
                source_path=str(ingested.local_path),
                subdir="uploads",
                filename=f"{asset.id}{Path(ingested.local_path).suffix.lower()}",
            )
            self._finalize_asset(asset, stored_relative_path)
        except IngestionError as exc:
            logger.warning("Upload ingestion failed for asset %s: %s", asset.id, exc)
            asset.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        return asset

    def ingest_youtube(self, url: str, rights_confirmed: bool) -> VideoAsset:
        asset = VideoAsset(
            source_type=SourceType.YOUTUBE,
            source_reference=url,
            status=AssetStatus.DOWNLOADING,
            rights_confirmed=rights_confirmed,
        )
        self.session.add(asset)
        self.session.flush()

        try:
            source = self._get_source(SourceType.YOUTUBE, rights_confirmed=rights_confirmed)
            source.validate(url)

            download_dir = self.storage.resolve("downloads")
            ingested = source.fetch(url, destination_dir=download_dir)

            asset.status = AssetStatus.PROCESSING
            self.session.flush()

            stored_relative_path = self.storage.save_file(
                source_path=str(ingested.local_path),
                subdir="downloads",
                filename=f"{asset.id}{ingested.local_path.suffix.lower()}",
            )
            asset.original_filename = ingested.original_filename
            self._finalize_asset(asset, stored_relative_path)
        except IngestionError as exc:
            logger.warning("YouTube ingestion failed for asset %s: %s", asset.id, exc)
            asset.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        return asset

    def _finalize_asset(self, asset: VideoAsset, stored_relative_path: str) -> None:
        """Extract metadata for a stored file and mark the asset ready."""
        absolute_path = self.storage.resolve(stored_relative_path)
        metadata = extract_metadata(absolute_path)  # raises IngestionError subclasses

        asset.local_path = stored_relative_path
        asset.duration_seconds = metadata.duration_seconds
        asset.width = metadata.width
        asset.height = metadata.height
        asset.fps = metadata.fps
        asset.video_codec = metadata.video_codec
        asset.has_audio = metadata.has_audio
        asset.file_size_bytes = metadata.file_size_bytes

        if settings.max_video_duration_seconds and metadata.duration_seconds > settings.max_video_duration_seconds:
            from app.pipeline.ingestion.errors import InvalidDurationError

            raise InvalidDurationError(
                f"Video duration {metadata.duration_seconds:.1f}s exceeds the "
                f"configured maximum of {settings.max_video_duration_seconds}s."
            )

        asset.status = AssetStatus.READY
