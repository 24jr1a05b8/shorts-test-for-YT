"""
Transcription backend abstraction.

Every way of turning an audio file into timestamped text (faster-whisper
today, a hosted transcription API later) implements this interface.
`TranscriptionService` and everything downstream (Phase 3 candidate
detection) is written against this interface and the normalized
`TranscriptionResult` / `TranscriptionSegmentResult` types only — never
against faster-whisper types directly. This mirrors the
`IngestionSource` abstraction from Phase 1 (app/pipeline/ingestion/base.py).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class TranscriptionSegmentResult:
    """A single timestamped segment, already normalized (validated,
    monotonic, sequence-numbered) regardless of which backend produced it."""

    start_time: float
    end_time: float
    text: str
    sequence: int


@dataclass(frozen=True)
class TranscriptionResult:
    """Result of successfully transcribing one audio file."""

    language: str
    duration_seconds: float
    segments: list[TranscriptionSegmentResult] = field(default_factory=list)

    # --- Reproducibility / performance metadata (Phase 2 requirement 10). ---
    model_size: str = ""
    device: str = ""
    compute_type: str = ""
    transcription_seconds: float = 0.0

    @property
    def realtime_factor(self) -> float | None:
        """<1.0 means transcription ran faster than realtime (e.g. 0.43x
        means a 10 minute video took 4m20s to transcribe)."""
        if self.transcription_seconds <= 0:
            return None
        return self.transcription_seconds / max(self.duration_seconds, 1e-6)


class TranscriptionBackend(ABC):
    """Abstract base for anything that can turn audio into a TranscriptionResult."""

    @abstractmethod
    def transcribe(self, audio_path: Path, language: str | None = None) -> TranscriptionResult:
        """
        Transcribe the audio file at `audio_path`.

        Args:
            audio_path: absolute path to a local audio file.
            language: ISO 639-1 code to force a language, or None to let the
                backend auto-detect.

        Raises:
            ModelLoadError, TranscriptionBackendError (see
            app/pipeline/transcription/errors.py) — never a raw backend
            exception.
        """
