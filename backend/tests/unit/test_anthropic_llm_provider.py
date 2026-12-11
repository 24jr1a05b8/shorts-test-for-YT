from __future__ import annotations

import httpx
import pytest

from app.pipeline.llm.anthropic_provider import ANTHROPIC_API_URL, AnthropicLLMProvider
from app.pipeline.llm.errors import LLMConfigurationError, LLMRequestError, LLMResponseError


class _FakeResponse:
    def __init__(self, status_code, json_data=None, text=""):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text

    def json(self):
        if self._json_data is None:
            raise ValueError("no json body")
        return self._json_data


def test_complete_missing_api_key_raises_configuration_error():
    provider = AnthropicLLMProvider(api_key=None, model="claude-sonnet-5")

    with pytest.raises(LLMConfigurationError):
        provider.complete("system", "user")


def test_complete_success_extracts_text_and_concatenates_blocks(monkeypatch):
    def fake_post(url, json, headers, timeout):
        assert url == ANTHROPIC_API_URL
        assert headers["x-api-key"] == "test-key"
        assert json["model"] == "claude-sonnet-5"
        return _FakeResponse(
            200,
            json_data={"content": [{"type": "text", "text": "hello "}, {"type": "text", "text": "world"}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = AnthropicLLMProvider(api_key="test-key", model="claude-sonnet-5")

    response = provider.complete("system", "user")

    assert response.text == "hello world"
    assert response.model == "claude-sonnet-5"
    assert response.provider == "anthropic"


def test_complete_ignores_non_text_blocks(monkeypatch):
    def fake_post(url, json, headers, timeout):
        return _FakeResponse(
            200,
            json_data={
                "content": [
                    {"type": "tool_use", "name": "whatever"},
                    {"type": "text", "text": "the real answer"},
                ]
            },
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = AnthropicLLMProvider(api_key="k", model="m")

    response = provider.complete("system", "user")

    assert response.text == "the real answer"


def test_complete_wraps_transport_error(monkeypatch):
    def fake_post(url, json, headers, timeout):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = AnthropicLLMProvider(api_key="k", model="m")

    with pytest.raises(LLMRequestError):
        provider.complete("system", "user")


def test_complete_wraps_non_200_status(monkeypatch):
    def fake_post(url, json, headers, timeout):
        return _FakeResponse(401, text='{"error": "unauthorized"}')

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = AnthropicLLMProvider(api_key="bad-key", model="m")

    with pytest.raises(LLMRequestError) as exc_info:
        provider.complete("system", "user")
    assert "401" in exc_info.value.message


def test_complete_wraps_unexpected_response_shape(monkeypatch):
    def fake_post(url, json, headers, timeout):
        return _FakeResponse(200, json_data={"unexpected": "shape"})

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = AnthropicLLMProvider(api_key="k", model="m")

    with pytest.raises(LLMResponseError):
        provider.complete("system", "user")


def test_complete_wraps_empty_completion(monkeypatch):
    def fake_post(url, json, headers, timeout):
        return _FakeResponse(200, json_data={"content": [{"type": "text", "text": "   "}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = AnthropicLLMProvider(api_key="k", model="m")

    with pytest.raises(LLMResponseError):
        provider.complete("system", "user")


def test_complete_passes_temperature_and_max_tokens(monkeypatch):
    captured = {}

    def fake_post(url, json, headers, timeout):
        captured.update(json)
        return _FakeResponse(200, json_data={"content": [{"type": "text", "text": "ok"}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = AnthropicLLMProvider(api_key="k", model="m")

    provider.complete("system", "user", temperature=0.7, max_tokens=999)

    assert captured["temperature"] == 0.7
    assert captured["max_tokens"] == 999
