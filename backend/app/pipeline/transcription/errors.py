"""
Domain-specific exceptions for the transcription pipeline.

Same rule as ingestion (app/pipeline/ingestion/errors.py): every failure maps
to a specific, user-facing reason so the service/API layer never has to
guess what went wrong or leak a raw faster-whisper/ffmpeg traceback.
"""
from __future__ import annotations


class TranscriptionError(Exception):
    """Base class for all transcription-related failures."""

    #: Machine-readable error code returned to API clients.
    code: str = "transcription_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class VideoAssetNotFoundError(TranscriptionError):
    code = "video_asset_not_found"


class VideoAssetNotReadyError(TranscriptionError):
    """Raised when transcription is requested for a VideoAsset that Phase 1
    ingestion has not (yet) marked READY (e.g. still processing, or failed)."""

    code = "video_asset_not_ready"


class AudioExtractionError(TranscriptionError):
    code = "audio_extraction_failed"


class NoAudioInVideoError(TranscriptionError):
    """Raised when the source video has no usable audio track. This is a
    valid, expected outcome (Transcript.status becomes NO_AUDIO) — the
    service layer catches this specifically and does NOT treat it as a
    failure."""

    code = "no_audio_in_video"


class FfmpegNotAvailableError(TranscriptionError):
    code = "ffmpeg_not_available"


class ModelLoadError(TranscriptionError):
    """The configured Whisper model could not be loaded (bad model size,
    unavailable compute type, download failure, etc.)."""

    code = "model_load_failed"


class TranscriptionBackendError(TranscriptionError):
    """The transcription backend (e.g. faster-whisper) failed while
    processing audio it was otherwise able to load."""

    code = "transcription_backend_failed"


class InvalidSegmentDataError(TranscriptionError):
    """A backend returned segment data that failed normalization/validation
    (e.g. non-monotonic or missing timestamps)."""

    code = "invalid_segment_data"
