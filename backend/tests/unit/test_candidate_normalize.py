from __future__ import annotations

from app.pipeline.candidates.detector import TranscriptSegmentInput
from app.pipeline.candidates.normalize import normalize_candidates

SEGMENTS = [
    TranscriptSegmentInput(start_time=0.0, end_time=5.0, text="Welcome back to the channel.", sequence=0),
    TranscriptSegmentInput(start_time=5.0, end_time=12.0, text="Today we're going to talk about focus.", sequence=1),
    TranscriptSegmentInput(start_time=12.0, end_time=20.0, text="Let's dive right in.", sequence=2),
]
DURATION = 20.0


def _candidate(**overrides):
    base = {
        "start_time": 0.0,
        "end_time": 10.0,
        "title": "A great hook",
        "transcript_excerpt": "whatever the LLM guessed",
        "reason": "Strong opening line.",
        "confidence": 0.8,
    }
    base.update(overrides)
    return base


def test_normalize_valid_candidate_derives_excerpt_from_real_transcript():
    result = normalize_candidates([_candidate()], SEGMENTS, DURATION)

    assert len(result) == 1
    assert result[0].title == "A great hook"
    # The excerpt is derived from the real transcript, not trusted from the LLM.
    assert "Welcome back to the channel." in result[0].transcript_excerpt
    assert "Today we're going to talk about focus." in result[0].transcript_excerpt
    assert result[0].transcript_excerpt != "whatever the LLM guessed"


def test_normalize_empty_list_returns_empty():
    assert normalize_candidates([], SEGMENTS, DURATION) == []


def test_normalize_drops_non_dict_element():
    assert normalize_candidates(["not a dict", 42, None], SEGMENTS, DURATION) == []


def test_normalize_drops_candidate_missing_required_keys():
    raw = {"start_time": 0.0, "end_time": 5.0, "title": "x"}  # missing transcript_excerpt, reason
    assert normalize_candidates([raw], SEGMENTS, DURATION) == []


def test_normalize_drops_non_numeric_timestamps():
    result = normalize_candidates([_candidate(start_time="soon", end_time=10.0)], SEGMENTS, DURATION)
    assert result == []


def test_normalize_drops_boolean_timestamps():
    # bool is a subclass of int in Python — must not slip through isinstance(x, (int, float)).
    result = normalize_candidates([_candidate(start_time=True, end_time=10.0)], SEGMENTS, DURATION)
    assert result == []


def test_normalize_drops_negative_start():
    assert normalize_candidates([_candidate(start_time=-1.0, end_time=5.0)], SEGMENTS, DURATION) == []


def test_normalize_drops_inverted_timestamps():
    assert normalize_candidates([_candidate(start_time=8.0, end_time=3.0)], SEGMENTS, DURATION) == []


def test_normalize_drops_zero_length_candidate():
    assert normalize_candidates([_candidate(start_time=5.0, end_time=5.0)], SEGMENTS, DURATION) == []


def test_normalize_drops_candidate_exceeding_duration():
    result = normalize_candidates([_candidate(start_time=15.0, end_time=45.0)], SEGMENTS, DURATION)
    assert result == []


def test_normalize_tolerates_tiny_overshoot_past_duration():
    # 20.3 vs duration 20.0 is within the 0.5s tolerance.
    result = normalize_candidates([_candidate(start_time=15.0, end_time=20.3)], SEGMENTS, DURATION)
    assert len(result) == 1


def test_normalize_drops_candidate_with_no_transcript_overlap():
    # A window entirely past the last real segment (e.g. hallucinated).
    result = normalize_candidates([_candidate(start_time=20.0, end_time=20.4)], SEGMENTS, DURATION)
    assert result == []


def test_normalize_drops_blank_title():
    assert normalize_candidates([_candidate(title="   ")], SEGMENTS, DURATION) == []


def test_normalize_drops_blank_reason():
    assert normalize_candidates([_candidate(reason="")], SEGMENTS, DURATION) == []


def test_normalize_tolerates_missing_confidence():
    raw = _candidate()
    del raw["confidence"]
    result = normalize_candidates([raw], SEGMENTS, DURATION)
    assert len(result) == 1
    assert result[0].confidence is None


def test_normalize_drops_out_of_range_confidence_but_keeps_candidate():
    result = normalize_candidates([_candidate(confidence=1.5)], SEGMENTS, DURATION)
    assert len(result) == 1
    assert result[0].confidence is None


def test_normalize_mixed_good_and_bad_keeps_only_valid_with_dense_sequence():
    raw = [
        _candidate(start_time=0.0, end_time=5.0, title="good one"),
        _candidate(start_time=8.0, end_time=3.0, title="bad, inverted"),
        _candidate(start_time=5.0, end_time=12.0, title="good two"),
    ]
    result = normalize_candidates(raw, SEGMENTS, DURATION)

    assert [c.title for c in result] == ["good one", "good two"]
