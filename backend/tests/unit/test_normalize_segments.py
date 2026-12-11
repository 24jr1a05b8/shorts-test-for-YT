from __future__ import annotations

from types import SimpleNamespace

from app.pipeline.transcription.normalize import normalize_segments


def _seg(start, end, text):
    return SimpleNamespace(start=start, end=end, text=text)


def test_normalize_valid_segments_assigns_sequence():
    raw = [_seg(0.0, 2.5, "Hello there."), _seg(2.5, 5.0, "General Kenobi.")]

    result = normalize_segments(raw)

    assert [s.sequence for s in result] == [0, 1]
    assert result[0].text == "Hello there."
    assert result[1].start_time == 2.5


def test_normalize_accepts_dict_segments():
    raw = [{"start": 0.0, "end": 1.0, "text": "hi"}]

    result = normalize_segments(raw)

    assert len(result) == 1
    assert result[0].text == "hi"


def test_normalize_empty_input_returns_empty_list():
    assert normalize_segments([]) == []


def test_normalize_drops_blank_text_segment():
    raw = [_seg(0.0, 1.0, "   "), _seg(1.0, 2.0, "real text")]

    result = normalize_segments(raw)

    assert len(result) == 1
    assert result[0].text == "real text"
    # Sequence numbers are dense after dropping, not sparse.
    assert result[0].sequence == 0


def test_normalize_drops_negative_start_timestamp():
    raw = [_seg(-1.0, 2.0, "bad start")]

    assert normalize_segments(raw) == []


def test_normalize_drops_inverted_timestamps():
    raw = [_seg(5.0, 3.0, "end before start")]

    assert normalize_segments(raw) == []


def test_normalize_drops_zero_length_segment():
    raw = [_seg(2.0, 2.0, "no duration")]

    assert normalize_segments(raw) == []


def test_normalize_drops_non_numeric_timestamps():
    raw = [_seg(None, "not-a-number", "garbage")]

    assert normalize_segments(raw) == []


def test_normalize_mixed_good_and_bad_segments_keeps_only_valid():
    raw = [
        _seg(0.0, 1.0, "good one"),
        _seg(1.0, 0.5, "bad, inverted"),
        _seg(1.0, 2.0, ""),  # blank text
        _seg(2.0, 3.0, "good two"),
    ]

    result = normalize_segments(raw)

    assert [s.text for s in result] == ["good one", "good two"]
    assert [s.sequence for s in result] == [0, 1]
