"""
Domain-specific exceptions for candidate detection.

Same rule as ingestion and transcription (app/pipeline/ingestion/errors.py,
app/pipeline/transcription/errors.py): every failure maps to a specific,
user-facing reason so the service/API layer never has to guess what went
wrong or leak a raw LLM/HTTP/JSON exception.
"""
from __future__ import annotations


class CandidateDetectionError(Exception):
    """Base class for all candidate-detection-related failures."""

    code: str = "candidate_detection_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class TranscriptNotFoundError(CandidateDetectionError):
    code = "transcript_not_found"


class TranscriptNotCompleteError(CandidateDetectionError):
    """Raised when candidate detection is requested for a video whose
    Transcript exists but isn't in COMPLETE status (still processing,
    no audio, or failed)."""

    code = "transcript_not_complete"


class EmptyTranscriptError(CandidateDetectionError):
    """Raised when a COMPLETE transcript has zero segments — nothing for a
    detector to analyze."""

    code = "empty_transcript"


class LLMDetectionFailedError(CandidateDetectionError):
    """The configured LLMProvider failed (any LLMError subclass) while this
    detector was using it."""

    code = "llm_detection_failed"


class InvalidCandidateOutputError(CandidateDetectionError):
    """The LLM's response was not usable as candidate data at all — not
    valid JSON, or not shaped as an array of objects. Per-candidate field
    issues (bad timestamps, blank text, etc.) are handled by silently
    dropping that candidate in normalize.py, not by raising this."""

    code = "invalid_candidate_output"
