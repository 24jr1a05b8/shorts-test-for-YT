from __future__ import annotations

from app.pipeline.visuals.spec import (
    DEFAULT_ASPECT_RATIO,
    KIDS_VISUAL_GUIDANCE,
    build_visual_spec,
    visual_guidance,
)

BASE = dict(
    sequence=0,
    scene_id="scene-1",
    topic="Why do rainbows have seven colors?",
    age_target="preschool",
    title="Rainbow Colors",
    learning_objective="Why seven colors.",
    hook="Have you ever seen a rainbow?",
    narration_text="  Look up!  ",
    visual_brief="  A bright sky after rain.  ",
)


def _spec(**overrides):
    params = {**BASE, **overrides}
    return build_visual_spec(**params)


def test_spec_includes_topic_plan_narration_and_brief():
    spec = _spec()

    assert "Why do rainbows have seven colors?" in spec.visual_description
    assert "Rainbow Colors" in spec.visual_description
    assert "Why seven colors." in spec.visual_description
    assert "Have you ever seen a rainbow?" in spec.visual_description
    # Narration/brief are trimmed.
    assert "Narration for this scene: Look up!" in spec.visual_description
    assert "Show: A bright sky after rain." in spec.visual_description
    assert spec.narration_text == "Look up!"


def test_spec_includes_kid_oriented_visual_direction():
    spec = _spec(age_target="preschool")

    assert "Visual direction for preschool" in spec.visual_description
    assert KIDS_VISUAL_GUIDANCE["preschool"] in spec.visual_description
    assert "cheerful" in spec.visual_description


def test_spec_propagates_age_target_and_has_guidance_per_bucket():
    for age_target in ("preschool", "early_elementary", "late_elementary"):
        spec = _spec(age_target=age_target)
        assert f"Visual direction for {age_target}" in spec.visual_description
        assert visual_guidance(age_target) == KIDS_VISUAL_GUIDANCE[age_target]


def test_spec_uses_safe_guidance_for_unknown_age_bucket():
    spec = _spec(age_target="not-a-bucket")

    assert "Visual direction for not-a-bucket" in spec.visual_description
    # Falls back rather than raising.
    assert len(visual_guidance("not-a-bucket")) > 0


def test_spec_defaults_to_vertical_nine_by_sixteen():
    spec = _spec()

    assert spec.aspect_ratio == DEFAULT_ASPECT_RATIO == "9:16"
    assert "9:16" in spec.visual_description
    assert "vertical short-form video" in spec.visual_description


def test_spec_dimensions_are_configuration_driven():
    spec = _spec(aspect_ratio="1:1", width=512, height=512)

    assert spec.aspect_ratio == "1:1"
    assert (spec.width, spec.height) == (512, 512)
    assert "1:1" in spec.visual_description


def test_spec_is_deterministic_for_the_same_inputs():
    first = _spec()
    second = _spec()

    assert first.visual_description == second.visual_description
    assert first == second


def test_spec_makes_no_safety_guarantee_claim():
    description = _spec().visual_description.lower()

    # Guidance only — A4 must never certify the produced visual.
    for claim in ("safe for all children", "guaranteed safe", "certified safe", "child-safe"):
        assert claim not in description


def test_spec_scene_numbering_is_one_based_for_humans():
    assert "Scene 1 of" in _spec(sequence=0).visual_description
    assert "Scene 3 of" in _spec(sequence=2).visual_description