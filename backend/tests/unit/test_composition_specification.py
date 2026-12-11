"""Composition specification (A6) — pure, deterministic, no-DB tests.

`resolve_segment_duration` is A6's core rule: narration duration wins,
then resolved scene timing, then the configured fallback. The script
estimate is deliberately NOT consulted (see module docstring in
app/pipeline/composition/spec.py). Placement is described-only:
full-frame cover, x=y=0.
"""
from __future__ import annotations

import json

import pytest

from app.pipeline.composition.spec import (
    DEFAULT_FIT_MODE,
    SPEC_VERSION,
    TIMING_FALLBACK,
    TIMING_NARRATION,
    TIMING_SCENE,
    CompositionSpecification,
    SegmentSpec,
    build_placement,
    resolve_segment_duration,
)


def test_narration_duration_wins_over_scene_and_fallback():
    resolved = resolve_segment_duration(
        narration_duration_seconds=4.5,
        scene_start_time=0.0,
        scene_end_time=9.0,
        fallback_seconds=3.0,
    )
    assert resolved.duration_seconds == 4.5
    assert resolved.source == TIMING_NARRATION


def test_scene_timing_used_when_no_narration():
    resolved = resolve_segment_duration(
        narration_duration_seconds=None,
        scene_start_time=2.0,
        scene_end_time=6.5,
        fallback_seconds=3.0,
    )
    assert resolved.duration_seconds == pytest.approx(4.5)
    assert resolved.source == TIMING_SCENE


def test_fallback_used_when_nothing_else_usable():
    resolved = resolve_segment_duration(
        narration_duration_seconds=None,
        scene_start_time=None,
        scene_end_time=None,
        fallback_seconds=3.0,
    )
    assert resolved.duration_seconds == 3.0
    assert resolved.source == TIMING_FALLBACK


@pytest.mark.parametrize(
    "narration,start,end,fallback",
    [
        (0.0, None, None, 3.0),  # zero narration duration is unusable
        (-1.0, None, None, 3.0),  # negative narration duration is unusable
        (None, 5.0, 5.0, 3.0),  # zero-length scene window is unusable
        (None, 6.0, 2.0, 3.0),  # inverted scene window is unusable
        (None, 2.0, None, 3.0),  # half-open scene window is unusable
    ],
)
def test_unusable_inputs_fall_back(narration, start, end, fallback):
    resolved = resolve_segment_duration(
        narration_duration_seconds=narration,
        scene_start_time=start,
        scene_end_time=end,
        fallback_seconds=fallback,
    )
    assert resolved.duration_seconds == fallback
    assert resolved.source == TIMING_FALLBACK


def test_no_usable_duration_at_all_raises():
    with pytest.raises(ValueError):
        resolve_segment_duration(
            narration_duration_seconds=None,
            scene_start_time=None,
            scene_end_time=None,
            fallback_seconds=0.0,
        )


def test_placement_is_full_frame_cover_described_only():
    placement = build_placement(1080, 1920)
    assert placement == {"x": 0, "y": 0, "width": 1080, "height": 1920, "fit": DEFAULT_FIT_MODE}


def test_specification_serializes_deterministically():
    spec = CompositionSpecification(
        spec_version=SPEC_VERSION,
        aspect_ratio="9:16",
        width=1080,
        height=1920,
        fps=30.0,
        duration_seconds=7.5,
        segments=[
            SegmentSpec(
                sequence=0,
                scene_id="scene-a",
                start_time=0.0,
                end_time=4.5,
                duration_seconds=4.5,
                timing_source=TIMING_NARRATION,
                visual_asset_id="visual-a",
                narration_asset_id="narr-a",
                placement=build_placement(1080, 1920),
                transition="cut",
            ),
            SegmentSpec(
                sequence=1,
                scene_id="scene-b",
                start_time=4.5,
                end_time=7.5,
                duration_seconds=3.0,
                timing_source=TIMING_FALLBACK,
                visual_asset_id="visual-b",
                narration_asset_id="narr-b",
                placement=build_placement(1080, 1920),
                transition="cut",
            ),
        ],
    )
    payload = json.loads(spec.to_json())
    assert payload["duration_seconds"] == 7.5
    assert payload["canvas"] == {"aspect_ratio": "9:16", "width": 1080, "height": 1920, "fps": 30.0}
    assert [s["sequence"] for s in payload["segments"]] == [0, 1]
    assert [s["timing_source"] for s in payload["segments"]] == [TIMING_NARRATION, TIMING_FALLBACK]
    # Segments are contiguous: each starts where the previous ended.
    assert payload["segments"][1]["start_time"] == payload["segments"][0]["end_time"]
