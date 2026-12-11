from __future__ import annotations

import pytest

from app.pipeline.llm.errors import LLMRequestError
from app.pipeline.llm.provider import LLMProvider, LLMResponse
from app.pipeline.planning.errors import InvalidPlanOutputError, PlanGenerationFailedError
from app.pipeline.planning.planner import (
    LLMContentPlanner,
    PlanningInput,
    age_target_guidance,
    normalize_content_plan,
    parse_json_object,
)

PLAN_JSON = (
    '{"title": "Rainbow Colors", '
    '"learning_objective": "Learn why rainbows show seven colors.", '
    '"hook": "Have you ever seen a rainbow after the rain?"}'
)


class _FakeProvider(LLMProvider):
    def __init__(self, text: str | None = None, error: Exception | None = None):
        self._text = text
        self._error = error
        self.captured: dict = {}

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        self.captured = {
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if self._error is not None:
            raise self._error
        return LLMResponse(text=self._text or "", model="fake-model", provider="fake")


def test_plan_success_returns_validated_plan():
    provider = _FakeProvider(text=PLAN_JSON)
    planner = LLMContentPlanner(provider, temperature=0.0, max_tokens=512)

    result = planner.plan(PlanningInput(topic="Why rainbows?", age_target="preschool"))

    assert result.title == "Rainbow Colors"
    assert result.learning_objective == "Learn why rainbows show seven colors."
    assert result.hook == "Have you ever seen a rainbow after the rain?"
    assert result.model == "fake-model"
    assert result.provider == "fake"
    assert provider.captured["max_tokens"] == 512


def test_plan_parses_markdown_fenced_json():
    provider = _FakeProvider(text=f"```json\n{PLAN_JSON}\n```")
    planner = LLMContentPlanner(provider)

    result = planner.plan(PlanningInput(topic="t", age_target="preschool"))

    assert result.title == "Rainbow Colors"


def test_plan_prompt_includes_topic_and_age_guidance():
    provider = _FakeProvider(text=PLAN_JSON)
    planner = LLMContentPlanner(provider)

    planner.plan(PlanningInput(topic="Why is the sky blue?", age_target="early_elementary"))

    user_prompt = provider.captured["user_prompt"]
    assert "Why is the sky blue?" in user_prompt
    assert "early_elementary" in user_prompt
    assert age_target_guidance("early_elementary") in user_prompt


def test_plan_non_json_raises_invalid_plan_output():
    planner = LLMContentPlanner(_FakeProvider(text="not json at all"))

    with pytest.raises(InvalidPlanOutputError) as exc_info:
        planner.plan(PlanningInput(topic="t", age_target="preschool"))

    assert exc_info.value.code == "invalid_plan_output"


def test_plan_missing_required_field_raises_invalid_plan_output():
    planner = LLMContentPlanner(_FakeProvider(text='{"title": "x", "learning_objective": "y"}'))

    with pytest.raises(InvalidPlanOutputError):
        planner.plan(PlanningInput(topic="t", age_target="preschool"))


def test_plan_json_array_raises_invalid_plan_output():
    planner = LLMContentPlanner(_FakeProvider(text="[]"))

    with pytest.raises(InvalidPlanOutputError):
        planner.plan(PlanningInput(topic="t", age_target="preschool"))


def test_plan_llm_failure_raises_plan_generation_failed():
    planner = LLMContentPlanner(_FakeProvider(error=LLMRequestError("network down")))

    with pytest.raises(PlanGenerationFailedError) as exc_info:
        planner.plan(PlanningInput(topic="t", age_target="preschool"))

    assert exc_info.value.code == "plan_generation_failed"


def test_normalize_content_plan_trims_whitespace():
    title, objective, hook = normalize_content_plan(
        {"title": "  A  ", "learning_objective": " B ", "hook": " C "}
    )
    assert (title, objective, hook) == ("A", "B", "C")


def test_parse_json_object_raises_value_error_on_garbage():
    with pytest.raises(ValueError):
        parse_json_object("<<not json>>")
