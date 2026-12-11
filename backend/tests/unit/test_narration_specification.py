from __future__ import annotations

from app.pipeline.narration.spec import (
    DEFAULT_AUDIO_FORMAT,
    DEFAULT_CHANNELS,
    DEFAULT_LANGUAGE,
    DEFAULT_SAMPLE_RATE,
    KIDS_DEFAULT_VOICES,
    KIDS_NARRATION_GUIDANCE,
    build_narration_spec,
    narration_guidance,
    resolve_voice,
)

TEXT = "Look up!  Sunlight bends."

BASE = dict(
    sequence=0,
    script_section_id="section-1",
    text=TEXT,
    age_target="preschool",
)


def _spec(**overrides):
    return build_narration_spec(**{**BASE, **overrides})


def test_spec_preserves_narration_text_exactly():
    spec = _spec()

    assert spec.text == TEXT
    assert spec.text is not None and spec.text == TEXT  # verbatim, not rewritten


def test_spec_preserves_sequence_and_section_id():
    spec = _spec(sequence=3, script_section_id="abc")

    assert spec.sequence == 3
    assert spec.script_section_id == "abc"


def test_spec_propagates_age_target_and_kid_guidance():
    spec = _spec(age_target="late_elementary")

    assert spec.age_target == "late_elementary"
    assert spec.speaking_style == KIDS_NARRATION_GUIDANCE["late_elementary"]


def test_guidance_and_voice_defaults_exist_for_every_age_bucket():
    for bucket in ("preschool", "early_elementary", "late_elementary"):
        assert narration_guidance(bucket) == KIDS_NARRATION_GUIDANCE[bucket]
        assert resolve_voice(bucket, None) == KIDS_DEFAULT_VOICES[bucket]


def test_guidance_falls_back_for_unknown_age_bucket():
    assert narration_guidance("not-a-bucket")
    assert resolve_voice("not-a-bucket", None)


def test_explicit_voice_overrides_age_default():
    assert resolve_voice("preschool", "my_custom_voice") == "my_custom_voice"
    assert resolve_voice("preschool", "   ") == KIDS_DEFAULT_VOICES["preschool"]


def test_spec_defaults_match_audio_conventions():
    spec = _spec()

    assert spec.language == DEFAULT_LANGUAGE == "en"
    assert spec.audio_format == DEFAULT_AUDIO_FORMAT == "wav"
    assert spec.sample_rate == DEFAULT_SAMPLE_RATE == 48000
    assert spec.channels == DEFAULT_CHANNELS == 1


def test_spec_honours_configuration_overrides():
    spec = _spec(language="fr", audio_format="mp3", sample_rate=22050, channels=2)

    assert spec.language == "fr"
    assert spec.audio_format == "mp3"
    assert spec.sample_rate == 22050
    assert spec.channels == 2


def test_spec_is_deterministic():
    assert _spec() == _spec()


def test_spec_makes_no_safety_guarantee_claim():
    spec = _spec()
    text = " ".join(
        [spec.speaking_style, spec.voice_id, spec.language, spec.text]
    ).lower()

    for claim in ("safe for all children", "guaranteed safe", "certified safe",
                  "child-safe"):
        assert claim not in text