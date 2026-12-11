"""
Composition specification (A6) — the deterministic description of *how* a
project's vertical video should be assembled.

Composition ≠ Render: everything here is data. No FFmpeg, no subprocess, no
encoding, no media file, no cropping or resizing — A6 only records what a
later render stage should do.

Timing strategy (deterministic, in priority order) for each scene:

  1. actual narration duration  — narration is the strongest signal for an
                                  authored, narration-led kids short
  2. scene's resolved timing     — Scene.start_time/end_time when A3 (or a
                                  later stage) has resolved them
  3. configured fallback         — CLIPMINER_COMPOSITION_FALLBACK_DURATION_SECONDS

`ScriptSection.estimated_seconds` is deliberately NOT used: it is an
authoring-time *estimate of the text length*, not scene timing, and scenes do
not map 1:1 to script sections. Keeping it out of the composition preserves the
distinction between script estimate, scene timing, actual narration duration,
and final composition duration — which is recorded per segment in
`timing_source` so it stays inspectable.

Kids-first *defaults* here are presentational only (vertical 9:16 canvas,
narration-led timing, simple cuts, one readable subject). This is NOT the
safety stage and makes no safety claim.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

TIMING_NARRATION = "narration"
TIMING_SCENE = "scene"
TIMING_FALLBACK = "fallback"

# Deterministic, renderer-neutral placement default: fill the canvas and let the
# renderer crop/center to fit. Described only — never executed here.
DEFAULT_FIT_MODE = "cover"

SPEC_VERSION = "1"


@dataclass(frozen=True)
class TimingResolution:
    """A segment duration plus where it came from."""

    duration_seconds: float
    source: str  # TIMING_NARRATION | TIMING_SCENE | TIMING_FALLBACK


def resolve_segment_duration(
    *,
    narration_duration_seconds: float | None,
    scene_start_time: float | None,
    scene_end_time: float | None,
    fallback_seconds: float,
) -> TimingResolution:
    """
    Resolve one scene's duration, preferring real narration audio.

    Raises ValueError if no usable duration can be resolved (the caller turns
    this into a domain error).
    """
    if narration_duration_seconds is not None and narration_duration_seconds > 0:
        return TimingResolution(float(narration_duration_seconds), TIMING_NARRATION)

    if (
        scene_start_time is not None
        and scene_end_time is not None
        and scene_end_time > scene_start_time
    ):
        return TimingResolution(float(scene_end_time - scene_start_time), TIMING_SCENE)

    if fallback_seconds > 0:
        return TimingResolution(float(fallback_seconds), TIMING_FALLBACK)

    raise ValueError("No usable segment duration could be resolved.")


def build_placement(width: int, height: int) -> dict:
    """Full-frame, centered, cover placement (described, never executed)."""
    return {"x": 0, "y": 0, "width": width, "height": height, "fit": DEFAULT_FIT_MODE}


@dataclass(frozen=True)
class SegmentSpec:
    """How one scene is placed in the final video."""

    sequence: int
    scene_id: str | None
    start_time: float
    end_time: float
    duration_seconds: float
    timing_source: str
    visual_asset_id: str | None
    narration_asset_id: str | None
    placement: dict
    transition: str

    def to_dict(self) -> dict:
        return {
            "sequence": self.sequence,
            "scene_id": self.scene_id,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_seconds": self.duration_seconds,
            "timing_source": self.timing_source,
            "visual_asset_id": self.visual_asset_id,
            "narration_asset_id": self.narration_asset_id,
            "placement": self.placement,
            "transition": self.transition,
        }


@dataclass(frozen=True)
class CompositionSpecification:
    """A complete, serializable description of the assembled video."""

    spec_version: str
    aspect_ratio: str
    width: int
    height: int
    fps: float
    duration_seconds: float
    segments: list[SegmentSpec] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "spec_version": self.spec_version,
            "canvas": {
                "aspect_ratio": self.aspect_ratio,
                "width": self.width,
                "height": self.height,
                "fps": self.fps,
            },
            "duration_seconds": self.duration_seconds,
            "segments": [segment.to_dict() for segment in self.segments],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=False)
