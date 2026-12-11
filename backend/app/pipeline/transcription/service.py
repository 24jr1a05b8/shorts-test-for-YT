"""
Transcription orchestration service.

Mirrors `IngestionService` (Phase 1, app/pipeline/ingestion/service.py):
this is the single entry point the API layer and the dev CLI script call.
It never touches faster-whisper or ffmpeg directly — only the
`TranscriptionBackend` interface and `audio.extract_audio`, both of which
hide those implementation details.

Flow:
    VideoAsset
        -> validate asset (exists, Phase 1 status == READY)
        -> obtain/extract audio (reused if already extracted)
        -> TranscriptionBackend.transcribe(...)
        -> persist Transcript + TranscriptSegments
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.transcript import Transcript, TranscriptSegment, TranscriptStatus
from app.models.video_asset import AssetStatus, VideoAsset
from app.pipeline.transcription.backend import TranscriptionBackend
from app.pipeline.transcription.errors import (
    NoAudioInVideoError,
    TranscriptionError,
    VideoAssetNotFoundError,
    VideoAssetNotReadyError,
)
from app.storage.base import StorageBackend

logger = get_logger(__name__)


class TranscriptionService:
    def __init__(self, storage: StorageBackend, session: Session, backend: TranscriptionBackend):
        self.storage = storage
        self.session = session
        self.backend = backend

    def transcribe_video(self, video_id: str, language: str | None = None) -> Transcript:
        """
        Transcribe `video_id`, persisting (and returning) its `Transcript`.

        Idempotent-ish: if a Transcript already exists for this video, it is
        reused as the row to update rather than creating a duplicate (the
        `video_asset_id` column is unique).

        Raises:
            VideoAssetNotFoundError: no VideoAsset with this id.
            VideoAssetNotReadyError: Phase 1 ingestion hasn't completed for
                this asset (status != READY).
            TranscriptionError subclasses: audio extraction or the
                transcription backend failed. `NoAudioInVideoError` is
                handled internally and does NOT propagate — it results in a
                Transcript with status=NO_AUDIO instead.
        """
        video_asset = self.session.get(VideoAsset, video_id)
        if video_asset is None:
            raise VideoAssetNotFoundError(f"No VideoAsset with id '{video_id}'.")
        if video_asset.status != AssetStatus.READY:
            raise VideoAssetNotReadyError(
                f"VideoAsset {video_id} is not ready for transcription "
                f"(status={video_asset.status.value})."
            )

        transcript = self._get_or_create_transcript(video_asset)
        transcript.status = TranscriptStatus.PROCESSING
        transcript.error_code = None
        transcript.error_message = None
        self.session.flush()

        try:
            if video_asset.has_audio is False:
                # Phase 1 already determined (via ffprobe) that this video
                # has no audio stream at all — skip extraction/whisper
                # entirely rather than paying for a doomed ffmpeg call.
                self._mark_no_audio(transcript)
            else:
                self._run_transcription(video_asset, transcript, language)
        except NoAudioInVideoError:
            self._mark_no_audio(transcript)
        except TranscriptionError as exc:
            logger.warning("Transcription failed for video %s: %s", video_id, exc)
            transcript.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        return transcript

    def _get_or_create_transcript(self, video_asset: VideoAsset) -> Transcript:
        existing = (
            self.session.query(Transcript)
            .filter(Transcript.video_asset_id == video_asset.id)
            .one_or_none()
        )
        if existing is not None:
            # Re-transcribing (e.g. after a failure, or with a different
            # language override) replaces this transcript's segments rather
            # than accumulating duplicates.
            existing.segments.clear()
            return existing

        transcript = Transcript(video_asset_id=video_asset.id, status=TranscriptStatus.PENDING)
        self.session.add(transcript)
        self.session.flush()
        return transcript

    def _mark_no_audio(self, transcript: Transcript) -> None:
        transcript.status = TranscriptStatus.NO_AUDIO
        transcript.language = None
        transcript.duration_seconds = None
        transcript.error_code = None
        transcript.error_message = None

    def _run_transcription(
        self, video_asset: VideoAsset, transcript: Transcript, language: str | None
    ) -> None:
        # Imported lazily to avoid a hard dependency on ffmpeg at module
        # import time for callers that never transcribe (mirrors the lazy
        # faster_whisper import in faster_whisper_backend.py).
        from app.pipeline.transcription.audio import extract_audio

        audio_relative_path = extract_audio(video_asset, self.storage)
        audio_absolute_path = self.storage.resolve(audio_relative_path)

        effective_language = language if language is not None else settings.whisper_language
        result = self.backend.transcribe(audio_absolute_path, language=effective_language)

        transcript.language = result.language
        transcript.duration_seconds = result.duration_seconds
        transcript.model_size = result.model_size
        transcript.device = result.device
        transcript.compute_type = result.compute_type
        transcript.transcription_seconds = result.transcription_seconds
        transcript.realtime_factor = result.realtime_factor
        transcript.status = TranscriptStatus.COMPLETE

        for seg in result.segments:
            transcript.segments.append(
                TranscriptSegment(
                    transcript_id=transcript.id,
                    start_time=seg.start_time,
                    end_time=seg.end_time,
                    text=seg.text,
                    sequence=seg.sequence,
                )
            )

        logger.info(
            "Persisted transcript for video %s: %d segments, language=%s, realtime_factor=%s",
            video_asset.id,
            len(result.segments),
            result.language,
            f"{result.realtime_factor:.2f}x" if result.realtime_factor is not None else "n/a",
        )
