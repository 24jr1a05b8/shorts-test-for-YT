"""
Narration specification (A5) — turning a ScriptSection into a
provider-neutral NarrationSpecification.

Keeps the A5 concepts separate (docs/kids-shorts-workflow.md §15):
a `ScriptSection` holds the authored narration text, this builds *how that
text should be spoken*, and `NarrationAsset` records what was produced.

Deterministic by construction: pure code-owned normalization of an existing
script section — no LLM, no vendor, no audio processing. The narration text is
passed through **verbatim** (never rewritten, rephrased, or translated): A5
speaks the script, it does not author it.

Kids-first *guidance* (voice/pacing defaults per age bucket) lives here, but
this is not the Kids Safety Validation stage and makes no safety claim.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.models.creation import AgeTarget

DEFAULT_LANGUAGE = "en"
DEFAULT_AUDIO_FORMAT = "wav"
DEFAULT_SAMPLE_RATE = 48000
DEFAULT_CHANNELS = 1

# Deterministic, code-owned speaking guidance + default voice reference per
# age bucket (not LLM-generated, not vendor-specific).
KIDS_NARRATION_GUIDANCE: dict[str, str] = {
    AgeTarget.PRESCHOOL.value: (
        "warm, gentle, unhurried; short clear phrases; friendly and reassuring"
    ),
    AgeTarget.EARLY_ELEMENTARY.value: (
        "warm and clear; moderate pace; upbeat and encouraging"
    ),
    AgeTarget.LATE_ELEMENTARY.value: (
        "clear and confident; natural pace; friendly and matter-of-fact"
    ),
}
_DEFAULT_NARRATION_GUIDANCE = "clear, warm and friendly; unhurried pace"

# Age-appropriate default voice *references* (provider-neutral labels, not
# vendor voice IDs). An explicit CLIPMINER_NARRATION_VOICE always wins.
KIDS_DEFAULT_VOICES: dict[str, str] = {
    AgeTarget.PRESCHOOL.value: "kids_preschool_soft",
    AgeTarget.EARLY_ELEMENTARY.value: "kids_early_elementary_bright",
    AgeTarget.LATE_ELEMENTARY.value: "kids_late_elementary_clear",
}
_DEFAULT_VOICE = "kids_default"


def narration_guidance(age_target: str) -> str:
    """Deterministic speaking guidance for an age bucket."""
    return KIDS_NARRATION_GUIDANCE.get(age_target, _DEFAULT_NARRATION_GUIDANCE)


def resolve_voice(age_target: str, configured_voice: str | None) -> str:
    """
    Pick the voice reference: an explicitly configured voice always wins,
    otherwise the age-appropriate default.
    """
    if configured_voice and configured_voice.strip():
        return configured_voice.strip()
    return KIDS_DEFAULT_VOICES.get(age_target, _DEFAULT_VOICE)


@dataclass(frozen=True)
class NarrationSpecification:
    """Normalized, provider-neutral instructions for narrating one section."""

    sequence: int
    script_section_id: str | None
    text: str
    language: str
    age_target: str
    voice_id: str
    audio_format: str
    sample_rate: int
    channels: int
    speaking_style: str


def build_narration_spec(
    *,
    sequence: int,
    script_section_id: str | None,
    text: str,
    age_target: str,
    language: str = DEFAULT_LANGUAGE,
    configured_voice: str | None = None,
    audio_format: str = DEFAULT_AUDIO_FORMAT,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
) -> NarrationSpecification:
    """
    Build the deterministic narration specification for a script section.

    `text` is preserved exactly as authored. Age target drives the speaking
    guidance and the default voice reference.
    """
    return NarrationSpecification(
        sequence=sequence,
        script_section_id=script_section_id,
        text=text,
        language=language,
        age_target=age_target,
        voice_id=resolve_voice(age_target, configured_voice),
        audio_format=audio_format,
        sample_rate=sample_rate,
        channels=channels,
        speaking_style=narration_guidance(age_target),
    )