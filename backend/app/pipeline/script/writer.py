"""
Script generation (A2) — the `ScriptWriter` abstraction and its LLM-backed
implementation.

Mirrors `LLMCandidateDetector` (app/pipeline/candidates/llm_detector.py):
talks only to `LLMProvider`, takes plain dataclasses (never the ORM), and
turns unusable output into `InvalidScriptOutputError` rather than leaking a
JSON/HTTP exception.

Structured output + deterministic structure validation: the LLM must return
a JSON object with a `sections` array; each usable section has a non-blank
`heading` and `narration`. Malformed individual sections are dropped (logged)
— but if *no* usable section remains, that's a hard failure. Section order is
assigned deterministically by position (the caller persists `sequence`).

Kids-first: the prompt is scoped to the project's `age_target`, and the plan
is passed in as context. Like the planner, this is a behavioral target, not a
safety certificate — that belongs to the later shared validation stage.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.core.logging import get_logger
from app.pipeline.llm.errors import LLMError
from app.pipeline.llm.provider import LLMProvider
from app.pipeline.planning.planner import age_target_guidance, parse_json_object
from app.pipeline.script.errors import InvalidScriptOutputError, ScriptGenerationFailedError

logger = get_logger(__name__)

SYSTEM_PROMPT = """You are a children's script writer for short, vertical educational videos. \
Given a content plan (title, learning objective, hook), write the spoken narration for a single \
short video, broken into a few ordered sections.

Each section is one small beat: a short heading and the exact words the narrator will say. \
Language must be simple and appropriate for the target audience; keep sentences short; stay \
positive, encouraging, and factual. Do NOT include stage directions, camera notes, timestamps, \
sound effects, or anything that is not spoken narration.

This is a writing goal, not a safety guarantee; the content is validated downstream.

Respond with ONLY a JSON object (no prose, no markdown code fences) with exactly one key:
  "sections": an array of objects, each with exactly these keys:
    "heading": string, a short section title
    "narration": string, the exact spoken words for this section
    "estimated_seconds": number, optional, your rough estimate for reading this section aloud

Do not add any other keys."""


@dataclass(frozen=True)
class ScriptInput:
    topic: str
    age_target: str
    title: str
    learning_objective: str
    hook: str


@dataclass(frozen=True)
class ScriptSectionResult:
    heading: str
    narration: str
    estimated_seconds: float | None = None


@dataclass(frozen=True)
class ScriptResult:
    sections: list[ScriptSectionResult] = field(default_factory=list)
    model: str = ""
    provider: str = ""


def normalize_sections(parsed) -> list[ScriptSectionResult]:
    """
    Deterministically validate a decoded script object into ordered sections.

    Raises `InvalidScriptOutputError` for a non-object, a missing/non-list
    `sections`, or a response with no usable section at all. Individually
    malformed sections (not an object, blank heading/narration) are dropped,
    matching the candidate normalizer's per-item filtering.
    """
    if not isinstance(parsed, dict):
        raise InvalidScriptOutputError(
            f"Expected a JSON object for the script, got {type(parsed).__name__}."
        )

    raw_sections = parsed.get("sections")
    if not isinstance(raw_sections, list):
        raise InvalidScriptOutputError("Script response is missing a 'sections' array.")

    sections: list[ScriptSectionResult] = []
    for i, raw in enumerate(raw_sections):
        if not isinstance(raw, dict):
            logger.warning("Dropping script section %d: not a JSON object.", i)
            continue

        heading = raw.get("heading")
        narration = raw.get("narration")
        if not isinstance(heading, str) or not heading.strip():
            logger.warning("Dropping script section %d: missing/blank heading.", i)
            continue
        if not isinstance(narration, str) or not narration.strip():
            logger.warning("Dropping script section %d: missing/blank narration.", i)
            continue

        estimated_seconds = raw.get("estimated_seconds")
        if (
            isinstance(estimated_seconds, bool)
            or not isinstance(estimated_seconds, (int, float))
            or estimated_seconds <= 0
        ):
            estimated_seconds = None
        else:
            estimated_seconds = float(estimated_seconds)

        sections.append(
            ScriptSectionResult(
                heading=heading.strip(),
                narration=narration.strip(),
                estimated_seconds=estimated_seconds,
            )
        )

    if not sections:
        raise InvalidScriptOutputError(
            "Script response contained no usable sections (all were blank or malformed)."
        )
    return sections


class ScriptWriter(ABC):
    @abstractmethod
    def write(self, script_input: ScriptInput) -> ScriptResult:
        """
        Produce an ordered script for `script_input`.

        Raises:
            CreationError (ScriptGenerationFailedError / InvalidScriptOutputError):
                on any failure. Never lets a raw LLM/HTTP/JSON exception escape.
        """


class LLMScriptWriter(ScriptWriter):
    def __init__(self, provider: LLMProvider, temperature: float = 0.0, max_tokens: int = 4096):
        self.provider = provider
        self.temperature = temperature
        self.max_tokens = max_tokens

    def write(self, script_input: ScriptInput) -> ScriptResult:
        user_prompt = (
            f"Topic: {script_input.topic}\n"
            f"Target audience: {script_input.age_target} "
            f"({age_target_guidance(script_input.age_target)})\n\n"
            f"Content plan:\n"
            f"  title: {script_input.title}\n"
            f"  learning_objective: {script_input.learning_objective}\n"
            f"  hook: {script_input.hook}\n\n"
            "Write the narration as an ordered list of short sections for a "
            "single vertical video (roughly 30-60 seconds in total)."
        )

        try:
            response = self.provider.complete(
                system_prompt=SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
        except LLMError as exc:
            raise ScriptGenerationFailedError(f"LLM call failed: {exc.message}") from exc

        try:
            parsed = parse_json_object(response.text)
        except ValueError as exc:
            raise InvalidScriptOutputError(str(exc)) from exc

        sections = normalize_sections(parsed)

        logger.info(
            "LLM script generation produced %d section(s) using %s/%s.",
            len(sections),
            response.provider,
            response.model,
        )
        return ScriptResult(sections=sections, model=response.model, provider=response.provider)

