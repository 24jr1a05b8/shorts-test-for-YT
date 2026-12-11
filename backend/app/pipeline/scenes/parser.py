"""
Scene breakdown (A3) — the `SceneParser` abstraction and its LLM-backed
implementation.

Mirrors `LLMCandidateDetector` / `LLMScriptWriter`: the parser talks only to
`LLMProvider`, takes plain dataclasses (never the ORM), and turns unusable
output into `InvalidSceneOutputError` rather than leaking a JSON/HTTP
exception.

A3 produces a **storyboard only**: no images, video, or audio are generated,
and no `VisualAsset` / `NarrationAsset` / `Composition` records exist. Each
scene carries the narration text for its beat plus a visual brief describing
what a later stage would show; absolute timing is resolved during composition
(A6), not here.

`parse_json_object` / `age_target_guidance` are shared helpers that currently
live in app/pipeline/planning/planner.py (A2) and are reused here rather than
duplicated; extracting them to a neutral module is a later cleanup.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.core.logging import get_logger
from app.pipeline.llm.errors import LLMError
from app.pipeline.llm.provider import LLMProvider
from app.pipeline.planning.planner import age_target_guidance, parse_json_object
from app.pipeline.scenes.errors import InvalidSceneOutputError, SceneGenerationFailedError

logger = get_logger(__name__)

SYSTEM_PROMPT = """You are a children's storyboard artist for short, vertical educational videos.

You turn an approved script into an ordered storyboard: a list of scenes that a later \
production stage (visuals, narration, composition) will build from. For each scene give:

- narration_text: the exact spoken words for that scene. Reuse the script's own narration; \
do not invent new narration and do not add stage directions or sound effects.
- visual_brief: one sentence describing what is on screen — simple, concrete, and appropriate \
for the target audience.
- script_section_sequence: the sequence number of the script section this scene comes from \
(include it when the scene maps to one section).

Do NOT include image-generation prompts, camera jargon, timestamps, duration estimates, \
audio cues, or anything about rendering — this is a storyboard, not a production file. Keep the \
scenes in the same order as the script.

This is a production-planning goal, not a safety guarantee; the content is validated downstream.

Respond with ONLY a JSON object (no prose, no markdown code fences) with exactly one key:
  "scenes": an array of objects, each with exactly these keys:
    "narration_text": string, the spoken words for this scene
    "visual_brief": string, what is shown on screen
    "script_section_sequence": number, optional, the script section's sequence number

Do not add any other keys."""


@dataclass(frozen=True)
class ScriptSectionInput:
    sequence: int
    heading: str
    narration: str
    estimated_seconds: float | None = None


@dataclass(frozen=True)
class SceneInput:
    topic: str
    age_target: str
    title: str
    learning_objective: str
    hook: str
    script_sections: list[ScriptSectionInput] = field(default_factory=list)


@dataclass(frozen=True)
class ParsedScene:
    narration_text: str
    visual_brief: str
    script_section_sequence: int | None = None


@dataclass(frozen=True)
class SceneResult:
    scenes: list[ParsedScene] = field(default_factory=list)
    model: str = ""
    provider: str = ""


def _format_script_sections(sections: list[ScriptSectionInput]) -> str:
    lines = []
    for section in sections:
        estimated = (
            "" if section.estimated_seconds is None else f" (est. {section.estimated_seconds:.0f}s)"
        )
        lines.append(
            f"[{section.sequence}] {section.heading}{estimated}\n"
            f"    {section.narration.strip()}"
        )
    return "\n".join(lines)


def normalize_scenes(parsed, valid_section_sequences: set[int]) -> list[ParsedScene]:
    """
    Deterministically validate a decoded storyboard object into ordered scenes.

    Each scene must be an object with non-blank `narration_text` and
    `visual_brief`. `script_section_sequence` is optional; when present it
    must reference a real script section, otherwise the scene is dropped
    (referencing a section that doesn't exist is a hallucination signal,
    mirroring how the candidate normalizer drops windows with no real
    transcript coverage).

    Raises `InvalidSceneOutputError` for a non-object, a missing/non-list
    `scenes`, or a storyboard with no usable scene at all.
    """
    if not isinstance(parsed, dict):
        raise InvalidSceneOutputError(
            f"Expected a JSON object for the storyboard, got {type(parsed).__name__}."
        )

    raw_scenes = parsed.get("scenes")
    if not isinstance(raw_scenes, list):
        raise InvalidSceneOutputError("Storyboard response is missing a 'scenes' array.")

    scenes: list[ParsedScene] = []
    for i, raw in enumerate(raw_scenes):
        if not isinstance(raw, dict):
            logger.warning("Dropping scene %d: not a JSON object.", i)
            continue

        narration_text = raw.get("narration_text")
        visual_brief = raw.get("visual_brief")
        if not isinstance(narration_text, str) or not narration_text.strip():
            logger.warning("Dropping scene %d: missing/blank narration_text.", i)
            continue
        if not isinstance(visual_brief, str) or not visual_brief.strip():
            logger.warning("Dropping scene %d: missing/blank visual_brief.", i)
            continue

        section_sequence = raw.get("script_section_sequence")
        if section_sequence is None:
            section_sequence = None
        elif (
            isinstance(section_sequence, bool)
            or not isinstance(section_sequence, int)
            or section_sequence not in valid_section_sequences
        ):
            logger.warning(
                "Dropping scene %d: script_section_sequence %r is not a real script section.",
                i,
                section_sequence,
            )
            continue

        scenes.append(
            ParsedScene(
                narration_text=narration_text.strip(),
                visual_brief=visual_brief.strip(),
                script_section_sequence=section_sequence,
            )
        )

    if not scenes:
        raise InvalidSceneOutputError(
            "Storyboard response contained no usable scenes (all were blank or malformed)."
        )
    return scenes


class SceneParser(ABC):
    @abstractmethod
    def parse(self, scene_input: SceneInput) -> SceneResult:
        """
        Produce an ordered storyboard for `scene_input`.

        Raises:
            CreationError (SceneGenerationFailedError / InvalidSceneOutputError):
                on any failure. Never lets a raw LLM/HTTP/JSON exception escape.
        """


class LLMSceneParser(SceneParser):
    def __init__(self, provider: LLMProvider, temperature: float = 0.0, max_tokens: int = 4096):
        self.provider = provider
        self.temperature = temperature
        self.max_tokens = max_tokens

    def parse(self, scene_input: SceneInput) -> SceneResult:
        user_prompt = (
            f"Topic: {scene_input.topic}\n"
            f"Target audience: {scene_input.age_target} "
            f"({age_target_guidance(scene_input.age_target)})\n\n"
            f"Content plan:\n"
            f"  title: {scene_input.title}\n"
            f"  learning_objective: {scene_input.learning_objective}\n"
            f"  hook: {scene_input.hook}\n\n"
            f"Script sections (in order):\n{_format_script_sections(scene_input.script_sections)}\n\n"
            "Break this script into an ordered storyboard."
        )

        try:
            response = self.provider.complete(
                system_prompt=SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
        except LLMError as exc:
            raise SceneGenerationFailedError(f"LLM call failed: {exc.message}") from exc

        try:
            parsed = parse_json_object(response.text)
        except ValueError as exc:
            raise InvalidSceneOutputError(str(exc)) from exc

        scenes = normalize_scenes(
            parsed, {section.sequence for section in scene_input.script_sections}
        )

        logger.info(
            "LLM scene breakdown produced %d scene(s) using %s/%s.",
            len(scenes),
            response.provider,
            response.model,
        )
        return SceneResult(scenes=scenes, model=response.model, provider=response.provider)

