"""
Anthropic implementation of LLMProvider.

Talks to the public Messages API directly over HTTPS via `httpx` (already a
project dependency for testing) rather than adding the full `anthropic` SDK
for a single-endpoint use case. Swap this module out — or add a sibling
module for a different vendor, selected via CLIPMINER_LLM_PROVIDER — without
touching CandidateDetector or the service layer.
"""
from __future__ import annotations

import httpx

from app.pipeline.llm.errors import LLMConfigurationError, LLMRequestError, LLMResponseError
from app.pipeline.llm.provider import LLMProvider, LLMResponse

ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_API_VERSION = "2023-06-01"


class AnthropicLLMProvider(LLMProvider):
    def __init__(self, api_key: str | None, model: str, timeout_seconds: float = 120.0):
        # Validated lazily in complete(), not here — mirrors FasterWhisperBackend,
        # where construction is cheap and the real check happens at call time.
        self._api_key = api_key
        self._model = model
        self._timeout_seconds = timeout_seconds

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        if not self._api_key:
            raise LLMConfigurationError(
                "No Anthropic API key configured (set CLIPMINER_LLM_API_KEY)."
            )

        payload = {
            "model": self._model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_API_VERSION,
            "content-type": "application/json",
        }

        try:
            response = httpx.post(
                ANTHROPIC_API_URL, json=payload, headers=headers, timeout=self._timeout_seconds
            )
        except httpx.HTTPError as exc:
            raise LLMRequestError(f"Request to Anthropic API failed: {exc}") from exc

        if response.status_code != 200:
            raise LLMRequestError(
                f"Anthropic API returned HTTP {response.status_code}: {response.text[:500]}"
            )

        try:
            data = response.json()
            blocks = data["content"]
            text = "".join(block["text"] for block in blocks if block.get("type") == "text")
        except (KeyError, ValueError, TypeError) as exc:
            raise LLMResponseError(f"Unexpected Anthropic API response shape: {exc}") from exc

        if not text.strip():
            raise LLMResponseError("Anthropic API returned an empty completion.")

        return LLMResponse(text=text, model=self._model, provider="anthropic")
