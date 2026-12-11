"""
Content planning (A2) — the `ContentPlanner` abstraction and its LLM-backed
implementation.

Mirrors `CandidateDetector`/`LLMCandidateDetector`
(app/pipeline/candidates/): the planner talks only to `LLMProvider` (never a
vendor SDK or HTTP client directly), takes plain dataclasses rather than the
SQLAlchemy models, and turns an unusable LLM response into a domain error
(`InvalidPlanOutputError`) instead of leaking a JSON/HTTP exception.

Kids-first: the prompt is explicitly scoped to the project's configured
`age_target` (via AGE_TARGET_GUIDANCE), and the output shape is validated
deterministically (`normalize_content_plan`). This is a *behavioral* target,
not a safety certificate — full kids-safety validation is the later shared
validation stage's job, not this one's.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.core.logging import get_logger
from app.models.creation import AgeTarget
from app.pipeline.llm.errors import LLMError
from app.pipeline.llm.provider import LLMProvider
from app.pipeline.planning.errors import InvalidPlanOutputError, PlanGenerationFailedError

logger = get_logger(__name__)

SYSTEM_PROMPT = """You are a children's content planner for short, vertical educational videos \
(e.g. YouTube Shorts). You plan a single short video about a given topic for a specific, young \
audience.

Everything you write must be appropriate for that audience: simple, concrete language; a \
positive, encouraging tone; and nothing scary, violent, sexual, or otherwise unsuitable for \
young children. If the topic cannot be made age-appropriate, still return the JSON object but \
describe the most appropriate factual angle you can.

This is a writing goal, not a safety guarantee; the content is validated downstream.

Respond with ONLY a JSON object (no prose, no markdown code fences) with exactly these keys:
  "title": string, a short working title for the video
  "learning_objective": string, one sentence describing what a child should take away
  "hook": string, one sentence opening that grabs attention in the first few seconds

Do not add any other keys."""


# Deterministic, code-owned age guidance (not LLM-generated) so the kids-first
# requirement is explicit and tied to the project's configured age bucket.
AGE_TARGET_GUIDANCE: dict[str, str] = {
    AgeTarget.PRESCHOOL.value: (
        "ages 3-5 (preschool): very simple words, short sentences, one concrete idea, "
        "gentle and playful tone"
    ),
    AgeTarget.EARLY_ELEMENTARY.value: (
        "ages 6-8 (early elementary): simple words, short sentences, a little more detail, "
        "upbeat tone"
    ),
    AgeTarget.LATE_ELEMENTARY.value: (
        "ages 9-11 (late elementary): clear language, short sentences, can include light "
        "factual detail"
    ),
}
_DEFAULT_AGE_GUIDANCE = "young children: simple words, short sentences, positive tone"


def age_target_guidance(age_target: str) -> str:
    """Deterministic guidance string for an age bucket (falls back safely)."""
    return AGE_TARGET_GUIDANCE.get(age_target, _DEFAULT_AGE_GUIDANCE)


def parse_json_object(raw_text: str):
    """
    Decode an LLM response that is expected to be a single JSON object.

    Tolerates a markdown code fence despite the prompt asking for none (same
    leniency as the candidate detector's `_parse_json_array`). Raises
    `ValueError` on anything that isn't decodable JSON; callers translate
    that into their own domain error.
    """
    text = raw_text.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM output was not valid JSON: {exc}") from exc


REQUIRED_PLAN_FIELDS = ("title", "learning_objective", "hook")


def normalize_content_plan(parsed) -> tuple[str, str, str]:
    """
    Deterministically validate a decoded plan object.

    Returns (title, learning_objective, hook), all non-blank. Raises
    `InvalidPlanOutputError` for a non-object or any missing/blank required
    field — a plan missing one of these is not usable, so (unlike candidate
    moments) this is a hard failure, not a per-item drop.
    """
    if not isinstance(parsed, dict):
        raise InvalidPlanOutputError(
            f"Expected a JSON object for the content plan, got {type(parsed).__name__}."
        )
    values: dict[str, str] = {}
    for field_name in REQUIRED_PLAN_FIELDS:
        value = parsed.get(field_name)
        if not isinstance(value, str) or not value.strip():
            raise InvalidPlanOutputError(
                f"Content plan is missing a non-empty '{field_name}' field."
            )
        values[field_name] = value.strip()
    return values["title"], values["learning_objective"], values["hook"]


@dataclass(frozen=True)
class PlanningInput:
    topic: str
    age_target: str


@dataclass(frozen=True)
class ContentPlanResult:
    """A validated content plan, regardless of which planner produced it."""

    title: str
    learning_objective: str
    hook: str
    model: str = ""
    provider: str = ""


class ContentPlanner(ABC):
    @abstractmethod
    def plan(self, planning_input: PlanningInput) -> ContentPlanResult:
        """
        Produce a content plan for `planning_input`.

        Raises:
            CreationError (PlanGenerationFailedError / InvalidPlanOutputError):
                on any failure. Never lets a raw LLM/HTTP/JSON exception escape.
        """


class LLMContentPlanner(ContentPlanner):
    def __init__(self, provider: LLMProvider, temperature: float = 0.0, max_tokens: int = 1024):
        self.provider = provider
        self.temperature = temperature
        self.max_tokens = max_tokens

    def plan(self, planning_input: PlanningInput) -> ContentPlanResult:
        user_prompt = (
            f"Topic: {planning_input.topic}\n"
            f"Target audience: {planning_input.age_target} "
            f"({age_target_guidance(planning_input.age_target)})\n"
            "Plan a single short vertical video (roughly 30-60 seconds when narrated)."
        )

        try:
            response = self.provider.complete(
                system_prompt=SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            )
        except LLMError as exc:
            raise PlanGenerationFailedError(f"LLM call failed: {exc.message}") from exc

        try:
            parsed = parse_json_object(response.text)
        except ValueError as exc:
            raise InvalidPlanOutputError(str(exc)) from exc

        title, learning_objective, hook = normalize_content_plan(parsed)

        logger.info(
            "LLM content planning produced a plan using %s/%s.",
            response.provider,
            response.model,
        )
        return ContentPlanResult(
            title=title,
            learning_objective=learning_objective,
            hook=hook,
            model=response.model,
            provider=response.provider,
        )

