"""
Candidate normalization/validation.

Mirrors app/pipeline/transcription/normalize.py: takes raw, already
JSON-decoded LLM output and returns validated, sequence-ready
`CandidateMomentResult` objects. Invalid individual candidates are dropped
(logged), not raised — this is validation-as-filtering, the same approach
transcription segment normalization uses for per-segment bad data. A
structurally invalid *response* (not a list at all, or elements that aren't
JSON objects) is a hard failure raised by the caller
(llm_detector.py's `_parse_json_array`) before this function ever runs.

Timestamp validation and "candidate text must correspond to the transcript
window" are both enforced here: a candidate's `transcript_excerpt` is never
trusted verbatim from the LLM. Instead it is *derived* from the real
`TranscriptSegmentInput`s that overlap `[start_time, end_time]` — this
guarantees, by construction, that the persisted excerpt actually reflects
what was said in that window, and a candidate whose window has zero
transcript coverage (e.g. a hallucinated or out-of-range timestamp) is
dropped rather than persisted with fabricated content.
"""
from __future__ import annotations

from app.core.logging import get_logger
from app.pipeline.candidates.detector import CandidateMomentResult, TranscriptSegmentInput

logger = get_logger(__name__)

REQUIRED_KEYS = {"start_time", "end_time", "title", "transcript_excerpt", "reason"}

# Tolerance for an LLM reporting an end_time a hair past the transcript's
# true duration (rounding in its own arithmetic) — not for hallucinated
# out-of-range candidates.
_DURATION_TOLERANCE_SECONDS = 0.5


def _derive_excerpt(segments: list[TranscriptSegmentInput], start: float, end: float) -> str | None:
    """Concatenate the real transcript text of every segment overlapping
    [start, end). Returns None if no segment overlaps at all."""
    overlapping = [seg.text.strip() for seg in segments if seg.end_time > start and seg.start_time < end]
    overlapping = [t for t in overlapping if t]
    if not overlapping:
        return None
    return " ".join(overlapping)


def normalize_candidates(
    raw_candidates: list,
    segments: list[TranscriptSegmentInput],
    duration_seconds: float,
) -> list[CandidateMomentResult]:
    if not raw_candidates:
        return []

    normalized: list[CandidateMomentResult] = []
    for i, raw in enumerate(raw_candidates):
        if not isinstance(raw, dict):
            logger.warning("Dropping candidate %d: not a JSON object (got %s).", i, type(raw).__name__)
            continue

        missing = REQUIRED_KEYS - raw.keys()
        if missing:
            logger.warning("Dropping candidate %d: missing required keys %s.", i, sorted(missing))
            continue

        start, end = raw.get("start_time"), raw.get("end_time")
        if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            logger.warning("Dropping candidate %d: non-numeric timestamps (start=%r, end=%r).", i, start, end)
            continue
        start, end = float(start), float(end)

        if start < 0 or end <= start:
            logger.warning("Dropping candidate %d: invalid start/end (%.2f, %.2f).", i, start, end)
            continue

        if end > duration_seconds + _DURATION_TOLERANCE_SECONDS:
            logger.warning(
                "Dropping candidate %d: end_time %.2f exceeds transcript duration %.2f.",
                i, end, duration_seconds,
            )
            continue

        title = raw.get("title")
        reason = raw.get("reason")
        if not isinstance(title, str) or not title.strip():
            logger.warning("Dropping candidate %d: missing/blank title.", i)
            continue
        if not isinstance(reason, str) or not reason.strip():
            logger.warning("Dropping candidate %d: missing/blank reason.", i)
            continue

        excerpt = _derive_excerpt(segments, start, end)
        if excerpt is None:
            logger.warning(
                "Dropping candidate %d: no transcript segment overlaps [%.2f, %.2f] — "
                "window has no real transcript coverage.", i, start, end,
            )
            continue

        confidence = raw.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not (0.0 <= float(confidence) <= 1.0):
            confidence = None  # tolerate a missing/bad confidence rather than dropping the whole candidate
        else:
            confidence = float(confidence)

        normalized.append(
            CandidateMomentResult(
                start_time=start,
                end_time=end,
                title=title.strip(),
                transcript_excerpt=excerpt,
                reason=reason.strip(),
                confidence=confidence,
            )
        )

    return normalized
