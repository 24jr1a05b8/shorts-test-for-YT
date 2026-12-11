"""
Domain-specific exceptions for the ingestion pipeline.

Rule 3 (master doc): errors must be explicit and understandable. Each error
type maps to a specific, user-facing reason so the API layer never has to
guess what went wrong or leak a raw traceback.
"""
from __future__ import annotations


class IngestionError(Exception):
    """Base class for all ingestion-related failures."""

    #: Machine-readable error code returned to API clients.
    code: str = "ingestion_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class UnsupportedFormatError(IngestionError):
    code = "unsupported_format"


class FileNotFoundOrUnreadableError(IngestionError):
    code = "file_unreadable"


class FileTooLargeError(IngestionError):
    code = "file_too_large"


class CorruptVideoError(IngestionError):
    code = "corrupt_video"


class NoAudioTrackError(IngestionError):
    code = "no_audio_track"


class InvalidDurationError(IngestionError):
    code = "invalid_duration"


class InvalidYouTubeUrlError(IngestionError):
    code = "invalid_youtube_url"


class RightsConfirmationRequiredError(IngestionError):
    code = "rights_confirmation_required"


class DownloadFailedError(IngestionError):
    code = "download_failed"


class MetadataExtractionError(IngestionError):
    code = "metadata_extraction_failed"


class FfmpegNotAvailableError(IngestionError):
    code = "ffmpeg_not_available"
