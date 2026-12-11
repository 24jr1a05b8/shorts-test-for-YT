"""
Visual specification (A4) — turning a Scene into a provider-neutral,
deterministic visual description.

This is the component that keeps the three concepts in
docs/kids-shorts-workflow.md §15 separate: a `Scene` says what happens, this
builds what visual should be produced, and `VisualAsset` records what was
actually produced (or that nothing was yet). Composition (A6) decides how it
is placed in the final video.

The description is built entirely in code (deterministic for a given scene +
project) rather than dumped from the scene object or asked of an LLM, so the
same inputs always yield the same specification. It includes the project's
age target and kid-oriented visual direction.

NOTE: this is *guidance*, not a safety guarantee. Nothing here certifies that
a produced visual is appropriate for children — the shared Kids Safety
Validation stage is responsible for that, not A4.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.models.creation import AgeTarget

# Vertical short-form video is the product target; provider-neutral and
# configuration-overridable (CLIPMINER_VISUAL_ASPECT_RATIO).
DEFAULT_ASPECT_RATIO = "9:16"

# Deterministic, code-owned visual direction per age bucket (not LLM-generated).
KIDS_VISUAL_GUIDANCE: dict[str, str] = {
    AgeTarget.PRESCHOOL.value: (
        "very simple cheerful illustration; one clear subject; big shapes; "
        "bright gentle colours; nothing scary, dark, or violent"
    ),
    AgeTarget.EARLY_ELEMENTARY.value: (
        "friendly illustration; one or two clear subjects; bright colours; "
        "simple background; nothing frightening or violent"
    ),
    AgeTarget.LATE_ELEMENTARY.value: (
        "clear educational illustration; clear subject and background; "
        "realistic but friendly; nothing graphic or frightening"
    ),
}
_DEFAULT_VISUAL_GUIDANCE = (
    "friendly educational illustration; one clear subject; simple background; "
    "nothing scary or violent"
)


def visual_guidance(age_target: str) -> str:
    """Deterministic kid-oriented visual direction for an age bucket."""
    return KIDS_VISUAL_GUIDANCE.get(age_target, _DEFAULT_VISUAL_GUIDANCE)


@dataclass(frozen=True)
class VisualSpec:
    """The deterministic visual specification for a single scene."""

    sequence: int
    scene_id: str | None
    narration_text: str
    visual_description: str
    aspect_ratio: str
    width: int | None = None
    height: int | None = None


def build_visual_spec(
    *,
    sequence: int,
    scene_id: str | None,
    topic: str,
    age_target: str,
    title: str,
    learning_objective: str,
    hook: str,
    narration_text: str,
    visual_brief: str,
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    width: int | None = None,
    height: int | None = None,
) -> VisualSpec:
    """
    Build the deterministic, provider-neutral visual specification for a scene.

    Incorporates the project's age target, topic, learning objective, opening
    hook, the scene's narration and visual brief, the required aspect ratio,
    and kid-oriented visual direction. Same inputs always produce the same
    output.
    """
    description = (
        f"Scene {sequence + 1} of a children's short video.\n"
        f"Topic: {topic}\n"
        f"Working title: {title}\n"
        f"Learning objective: {learning_objective}\n"
        f"Opening hook: {hook}\n"
        f"Narration for this scene: {narration_text.strip()}\n"
        f"Show: {visual_brief.strip()}\n"
        f"Visual direction for {age_target}: {visual_guidance(age_target)}\n"
        f"Aspect ratio: {aspect_ratio} (vertical short-form video)"
    )
    return VisualSpec(
        sequence=sequence,
        scene_id=scene_id,
        narration_text=narration_text.strip(),
        visual_description=description,
        aspect_ratio=aspect_ratio,
        width=width,
        height=height,
    )