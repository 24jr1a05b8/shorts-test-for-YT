from __future__ import annotations

import json

import pytest

from app.pipeline.llm.errors import LLMRequestError
from app.pipeline.llm.provider import LLMProvider, LLMResponse
from app.pipeline.scenes.errors import InvalidSceneOutputError, SceneGenerationFailedError
from app.pipeline.scenes.parser import (
    LLMSceneParser,
    SceneInput,
    ScriptSectionInput,
    normalize_scenes,
)

SECTIONS = [
    ScriptSectionInput(sequence=0, heading="Hook", narration="Look up!", estimated_seconds=3.0),
    ScriptSectionInput(sequence=1, heading="Why", narration="Sunlight bends.", estimated_seconds=5.0),
]

SCENE_INPUT = SceneInput(
    topic="Why do rainbows have seven colors?",
    age_target="preschool",
    title="Rainbow Colors",
    learning_objective="Why seven colors.",
    hook="Have you ever seen a rainbow?",
    script_sections=SECTIONS,
)

SCENE_JSON = json.dumps(
    {
        "scenes": [
            {
                "narration_text": "Look up!",
                "visual_brief": "A bright sky just after rain.",
                "script_section_sequence": 0,
            },
            {
                "narration_text": "Sunlight bends.",
                "visual_brief": "Light splitting into colors.",
                "script_section_sequence": 1,
            },
        ]
    }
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
            "max_tokens": max_tokens,
        }
        if self._error is not None:
            raise self._error
        return LLMResponse(text=self._text or "", model="fake-model", provider="fake")


def test_scene_success_returns_ordered_scenes():
    parser = LLMSceneParser(_FakeProvider(text=SCENE_JSON))

    result = parser.parse(SCENE_INPUT)

    assert [s.narration_text for s in result.scenes] == ["Look up!", "Sunlight bends."]
    assert result.scenes[0].visual_brief == "A bright sky just after rain."
    assert result.scenes[1].script_section_sequence == 1
    assert result.model == "fake-model"
    assert result.provider == "fake"


def test_scene_parses_markdown_fenced_json():
    parser = LLMSceneParser(_FakeProvider(text=f"```json\n{SCENE_JSON}\n```"))

    result = parser.parse(SCENE_INPUT)

    assert len(result.scenes) == 2


def test_scene_prompt_contains_age_target_plan_and_script_sections():
    provider = _FakeProvider(text=SCENE_JSON)
    parser = LLMSceneParser(provider)

    parser.parse(SCENE_INPUT)

    prompt = provider.captured["user_prompt"]
    assert "Why do rainbows have seven colors?" in prompt
    assert "preschool" in prompt
    assert "Rainbow Colors" in prompt
    assert "Why seven colors." in prompt
    assert "Have you ever seen a rainbow?" in prompt
    assert "[0] Hook" in prompt
    assert "[1] Why" in prompt
    assert "Look up!" in prompt
    assert "Sunlight bends." in prompt


def test_scene_non_json_raises_invalid_scene_output():
    parser = LLMSceneParser(_FakeProvider(text="not json at all"))

    with pytest.raises(InvalidSceneOutputError) as exc_info:
        parser.parse(SCENE_INPUT)

    assert exc_info.value.code == "invalid_scene_output"


def test_scene_non_object_raises_invalid_scene_output():
    parser = LLMSceneParser(_FakeProvider(text="[]"))

    with pytest.raises(InvalidSceneOutputError):
        parser.parse(SCENE_INPUT)


def test_scene_missing_scenes_key_raises_invalid_scene_output():
    parser = LLMSceneParser(_FakeProvider(text='{"storyboard": []}'))

    with pytest.raises(InvalidSceneOutputError):
        parser.parse(SCENE_INPUT)


def test_scene_scenes_not_a_list_raises_invalid_scene_output():
    parser = LLMSceneParser(_FakeProvider(text='{"scenes": "nope"}'))

    with pytest.raises(InvalidSceneOutputError):
        parser.parse(SCENE_INPUT)


def test_scene_empty_scenes_list_raises_invalid_scene_output():
    parser = LLMSceneParser(_FakeProvider(text='{"scenes": []}'))

    with pytest.raises(InvalidSceneOutputError):
        parser.parse(SCENE_INPUT)


def test_scene_all_scenes_blank_raises_invalid_scene_output():
    parser = LLMSceneParser(
        _FakeProvider(text=json.dumps({"scenes": [{"narration_text": " ", "visual_brief": "x"}]}))
    )

    with pytest.raises(InvalidSceneOutputError):
        parser.parse(SCENE_INPUT)


def test_scene_drops_malformed_items_and_keeps_valid_ones_in_order():
    parser = LLMSceneParser(
        _FakeProvider(
            text=json.dumps(
                {
                    "scenes": [
                        {"narration_text": "first", "visual_brief": "a"},
                        42,
                        {"narration_text": "", "visual_brief": "b"},
                        {"narration_text": "no brief", "visual_brief": ""},
                        {"narration_text": "second", "visual_brief": "c"},
                    ]
                }
            )
        )
    )

    result = parser.parse(SCENE_INPUT)

    assert [s.narration_text for s in result.scenes] == ["first", "second"]


def test_scene_drops_scene_with_unknown_script_section_sequence():
    parser = LLMSceneParser(
        _FakeProvider(
            text=json.dumps(
                {
                    "scenes": [
                        {"narration_text": "ok", "visual_brief": "a", "script_section_sequence": 0},
                        {"narration_text": "bad", "visual_brief": "b", "script_section_sequence": 99},
                    ]
                }
            )
        )
    )

    result = parser.parse(SCENE_INPUT)

    assert [s.narration_text for s in result.scenes] == ["ok"]


def test_scene_without_script_section_sequence_is_kept_as_none():
    parser = LLMSceneParser(
        _FakeProvider(text=json.dumps({"scenes": [{"narration_text": "a", "visual_brief": "b"}]}))
    )

    result = parser.parse(SCENE_INPUT)

    assert result.scenes[0].script_section_sequence is None


def test_scene_llm_failure_raises_scene_generation_failed():
    parser = LLMSceneParser(_FakeProvider(error=LLMRequestError("network down")))

    with pytest.raises(SceneGenerationFailedError) as exc_info:
        parser.parse(SCENE_INPUT)

    assert exc_info.value.code == "scene_generation_failed"


def test_normalize_scenes_preserves_order_without_adding_sequence():
    scenes = normalize_scenes(
        {
            "scenes": [
                {"narration_text": "a", "visual_brief": "1"},
                {"narration_text": "b", "visual_brief": "2"},
            ]
        },
        set(),
    )
    assert [s.narration_text for s in scenes] == ["a", "b"]

