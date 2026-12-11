from __future__ import annotations

import json

import pytest

from app.pipeline.llm.errors import LLMRequestError
from app.pipeline.llm.provider import LLMProvider, LLMResponse
from app.pipeline.script.errors import InvalidScriptOutputError, ScriptGenerationFailedError
from app.pipeline.script.writer import LLMScriptWriter, ScriptInput, normalize_sections

SCRIPT_JSON = json.dumps(
    {
        "sections": [
            {"heading": "Hook", "narration": "Look up at the sky!", "estimated_seconds": 3.0},
            {"heading": "Why", "narration": "Sunlight bends inside raindrops.", "estimated_seconds": 5},
        ]
    }
)

SCRIPT_INPUT = ScriptInput(
    topic="Why do rainbows have seven colors?",
    age_target="preschool",
    title="Rainbow Colors",
    learning_objective="Learn why rainbows show seven colors.",
    hook="Have you ever seen a rainbow?",
)


class _FakeProvider(LLMProvider):
    def __init__(self, text: str | None = None, error: Exception | None = None):
        self._text = text
        self._error = error
        self.captured: dict = {}

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        self.captured = {"system_prompt": system_prompt, "user_prompt": user_prompt}
        if self._error is not None:
            raise self._error
        return LLMResponse(text=self._text or "", model="fake-model", provider="fake")


def test_script_success_returns_ordered_sections():
    writer = LLMScriptWriter(_FakeProvider(text=SCRIPT_JSON))

    result = writer.write(SCRIPT_INPUT)

    assert [s.heading for s in result.sections] == ["Hook", "Why"]
    assert result.sections[0].narration == "Look up at the sky!"
    assert result.sections[1].estimated_seconds == 5.0
    assert result.model == "fake-model"
    assert result.provider == "fake"


def test_script_parses_markdown_fenced_json():
    writer = LLMScriptWriter(_FakeProvider(text=f"```\n{SCRIPT_JSON}\n```"))

    result = writer.write(SCRIPT_INPUT)

    assert len(result.sections) == 2


def test_script_prompt_includes_plan_and_age():
    provider = _FakeProvider(text=SCRIPT_JSON)
    writer = LLMScriptWriter(provider)

    writer.write(SCRIPT_INPUT)

    user_prompt = provider.captured["user_prompt"]
    assert "Why do rainbows have seven colors?" in user_prompt
    assert "preschool" in user_prompt
    assert "Learn why rainbows show seven colors." in user_prompt
    assert "Have you ever seen a rainbow?" in user_prompt


def test_script_drops_malformed_sections_keeps_valid_ones_in_order():
    writer = LLMScriptWriter(
        _FakeProvider(
            text=json.dumps(
                {
                    "sections": [
                        {"heading": "A", "narration": "first"},
                        42,
                        {"heading": "", "narration": "blank heading"},
                        {"heading": "B", "narration": "second"},
                    ]
                }
            )
        )
    )

    result = writer.write(SCRIPT_INPUT)

    assert [s.heading for s in result.sections] == ["A", "B"]


def test_script_all_sections_invalid_raises():
    writer = LLMScriptWriter(
        _FakeProvider(text=json.dumps({"sections": [{"heading": "", "narration": "x"}]}))
    )

    with pytest.raises(InvalidScriptOutputError) as exc_info:
        writer.write(SCRIPT_INPUT)

    assert exc_info.value.code == "invalid_script_output"


def test_script_missing_sections_key_raises():
    writer = LLMScriptWriter(_FakeProvider(text='{"foo": 1}'))

    with pytest.raises(InvalidScriptOutputError):
        writer.write(SCRIPT_INPUT)


def test_script_non_object_raises():
    writer = LLMScriptWriter(_FakeProvider(text="[]"))

    with pytest.raises(InvalidScriptOutputError):
        writer.write(SCRIPT_INPUT)


def test_script_non_json_raises():
    writer = LLMScriptWriter(_FakeProvider(text="definitely not json"))

    with pytest.raises(InvalidScriptOutputError):
        writer.write(SCRIPT_INPUT)


def test_script_llm_failure_raises_script_generation_failed():
    writer = LLMScriptWriter(_FakeProvider(error=LLMRequestError("boom")))

    with pytest.raises(ScriptGenerationFailedError) as exc_info:
        writer.write(SCRIPT_INPUT)

    assert exc_info.value.code == "script_generation_failed"


def test_script_bad_estimated_seconds_becomes_none():
    writer = LLMScriptWriter(
        _FakeProvider(
            text=json.dumps({"sections": [{"heading": "A", "narration": "x", "estimated_seconds": "abc"}]})
        )
    )

    result = writer.write(SCRIPT_INPUT)

    assert result.sections[0].estimated_seconds is None


def test_normalize_sections_assigns_no_sequence_but_preserves_order():
    sections = normalize_sections(
        {"sections": [{"heading": "1", "narration": "a"}, {"heading": "2", "narration": "b"}]}
    )
    assert [s.heading for s in sections] == ["1", "2"]
