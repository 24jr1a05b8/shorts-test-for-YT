"""
Candidate detection abstraction.

Every way of turning a transcript into candidate moments (an LLM today, a
heuristic/rules-based detector later) implements this interface.
`CandidateDetectionService` and the API/CLI depend only on this interface
and the plain dataclasses below — never on a vendor LLM SDK, FFmpeg,
FasterWhisper, file paths, or HTTP request objects. Mirrors
`TranscriptionBackend` (app/pipeline/transcription/backend.py).

Note `TranscriptInput`/`TranscriptSegmentInput` are deliberately plain
dataclasses, not the SQLAlchemy `Transcript`/`TranscriptSegment` models —
the detector never touches the ORM or a DB session; the service layer is
responsible for that translation (see service.py), exactly as
`FasterWhisperBackend.transcribe()` takes a bare `Path`, not a `VideoAsset`.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class TranscriptSegmentInput:
    start_time: float
    end_time: float
    text: str
    sequence: int


@dataclass(frozen=True)
class TranscriptInput:
    segments: list[TranscriptSegmentInput]
    duration_seconds: float
    language: str | None = None


@dataclass(frozen=True)
class CandidateMomentResult:
    """A single candidate moment, already normalized (validated timestamps,
    excerpt derived from real transcript segments) regardless of which
    detector produced it."""

    start_time: float
    end_time: float
    title: str
    transcript_excerpt: str
    reason: str
    confidence: float | None = None


@dataclass(frozen=True)
class CandidateDetectionResult:
    candidates: list[CandidateMomentResult] = field(default_factory=list)
    model: str = ""
    provider: str = ""


class CandidateDetector(ABC):
    @abstractmethod
    def detect(self, transcript: TranscriptInput) -> CandidateDetectionResult:
        """
        Analyze `transcript` and return candidate moments.

        Raises:
            CandidateDetectionError (or a subclass, see errors.py): on any
            failure. Never lets a raw LLM/HTTP/JSON-parsing exception
            escape.
        """
