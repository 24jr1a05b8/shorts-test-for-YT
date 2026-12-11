"""
Segment normalization.

Converts whatever a transcription backend produces (duck-typed objects or
dicts with start/end/text) into a clean, validated list of
`TranscriptionSegmentResult`. Kept as a standalone, pure function so it can
be unit-tested directly against edge cases (invalid timestamps, empty
transcripts) without needing a real or mocked Whisper model.
"""
from __future__ import annotations

from typing import Any, Iterable

from app.core.logging import get_logger
from app.pipeline.transcription.backend import TranscriptionSegmentResult

logger = get_logger(__name__)


def _get(raw: Any, key: str) -> Any:
    """Support both attribute-style (e.g. faster-whisper's Segment namedtuple)
    and dict-style raw segments, so callers/tests can use either."""
    if isinstance(raw, dict):
        return raw.get(key)
    return getattr(raw, key, None)


def normalize_segments(raw_segments: Iterable[Any]) -> list[TranscriptionSegmentResult]:
    """
    Validate and normalize raw segments into `TranscriptionSegmentResult`s.

    Segments are dropped (with a warning logged, not an exception) when they
    have blank text or non-finite/negative/inverted timestamps — a few bad
    segments shouldn't fail an otherwise-good transcription. An empty input
    (or an input that normalizes to nothing) simply yields an empty list;
    that's a valid outcome, not an error.
    """
    normalized: list[TranscriptionSegmentResult] = []
    sequence = 0

    for raw in raw_segments:
        start = _get(raw, "start")
        end = _get(raw, "end")
        text = _get(raw, "text")

        try:
            start_f = float(start)
            end_f = float(end)
        except (TypeError, ValueError):
            logger.warning("Dropping segment with non-numeric timestamps: start=%r end=%r", start, end)
            continue

        text_clean = (text or "").strip()
        if not text_clean:
            logger.info("Dropping empty-text segment at [%.2f, %.2f].", start_f, end_f)
            continue

        if start_f < 0 or end_f <= start_f:
            logger.warning(
                "Dropping segment with invalid/non-monotonic timestamps: start=%.3f end=%.3f", start_f, end_f
            )
            continue

        normalized.append(
            TranscriptionSegmentResult(
                start_time=round(start_f, 3),
                end_time=round(end_f, 3),
                text=text_clean,
                sequence=sequence,
            )
        )
        sequence += 1

    return normalized
