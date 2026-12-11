from __future__ import annotations

import json

import pytest

from app.pipeline.candidates.detector import TranscriptInput, TranscriptSegmentInput
from app.pipeline.candidates.errors import InvalidCandidateOutputError, LLMDetectionFailedError
from app.pipeline.candidates.llm_detector import LLMCandidateDetector
from app.pipeline.llm.errors import LLMRequestError
from app.pipeline.llm.provider import LLMProvider, LLMResponse

TRANSCRIPT = TranscriptInput(
    segments=[
        TranscriptSegmentInput(start_time=0.0, end_time=5.0, text="Welcome back.", sequence=0),
        TranscriptSegmentInput(start_time=5.0, end_time=10.0, text="Let's begin.", sequence=1),
    ],
    duration_seconds=10.0,
    language="en",
)

VALID_CANDIDATE = {
    "start_time": 0.0,
    "end_time": 10.0,
    "title": "Strong opening",
    "transcript_excerpt": "anything, will be overridden",
    "reason": "Hooks the viewer immediately.",
    "confidence": 0.9,
}


class _StubProvider(LLMProvider):
    def __init__(self, text=None, error=None):
        self._text = text
        self._error = error
        self.calls = []

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        self.calls.append((system_prompt, user_prompt, temperature, max_tokens))
        if self._error:
            raise self._error
        return LLMResponse(text=self._text, model="test-model", provider="test-provider")


def test_detect_success_returns_normalized_candidates():
    provider = _StubProvider(text=json.dumps([VALID_CANDIDATE]))
    detector = LLMCandidateDetector(provider=provider)

    result = detector.detect(TRANSCRIPT)

    assert len(result.candidates) == 1
    assert result.candidates[0].title == "Strong opening"
    assert result.model == "test-model"
    assert result.provider == "test-provider"
    assert len(provider.calls) == 1


def test_detect_passes_configured_temperature_and_max_tokens():
    provider = _StubProvider(text="[]")
    detector = LLMCandidateDetector(provider=provider, temperature=0.3, max_tokens=1234)

    detector.detect(TRANSCRIPT)

    _, _, temperature, max_tokens = provider.calls[0]
    assert temperature == 0.3
    assert max_tokens == 1234


def test_detect_empty_array_is_valid_zero_candidates():
    provider = _StubProvider(text="[]")
    detector = LLMCandidateDetector(provider=provider)

    result = detector.detect(TRANSCRIPT)

    assert result.candidates == []


def test_detect_tolerates_markdown_fenced_json():
    provider = _StubProvider(text=f"```json\n{json.dumps([VALID_CANDIDATE])}\n```")
    detector = LLMCandidateDetector(provider=provider)

    result = detector.detect(TRANSCRIPT)

    assert len(result.candidates) == 1


def test_detect_raises_invalid_output_error_on_non_json_text():
    provider = _StubProvider(text="Sure! Here are some great moments for your video:")
    detector = LLMCandidateDetector(provider=provider)

    with pytest.raises(InvalidCandidateOutputError):
        detector.detect(TRANSCRIPT)


def test_detect_raises_invalid_output_error_when_not_an_array():
    provider = _StubProvider(text=json.dumps({"candidates": [VALID_CANDIDATE]}))
    detector = LLMCandidateDetector(provider=provider)

    with pytest.raises(InvalidCandidateOutputError):
        detector.detect(TRANSCRIPT)


def test_detect_wraps_llm_provider_failure():
    provider = _StubProvider(error=LLMRequestError("network exploded"))
    detector = LLMCandidateDetector(provider=provider)

    with pytest.raises(LLMDetectionFailedError) as exc_info:
        detector.detect(TRANSCRIPT)

    assert "network exploded" in exc_info.value.message


def test_detect_empty_transcript_short_circuits_without_calling_provider():
    provider = _StubProvider(text="should never be read")
    detector = LLMCandidateDetector(provider=provider)
    empty_transcript = TranscriptInput(segments=[], duration_seconds=0.0, language="en")

    result = detector.detect(empty_transcript)

    assert result.candidates == []
    assert provider.calls == []
