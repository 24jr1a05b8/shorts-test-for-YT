"""
LLM provider abstraction.

Every way of turning a prompt into completion text (Anthropic today, another
vendor later) implements this interface. `CandidateDetector` and everything
above it depend only on this interface and `LLMResponse` — never on a
vendor SDK or HTTP client type directly. Mirrors `TranscriptionBackend`
(app/pipeline/transcription/backend.py).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class LLMResponse:
    """A normalized completion, regardless of which provider produced it."""

    text: str
    model: str
    provider: str


class LLMProvider(ABC):
    @abstractmethod
    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        """
        Send a single-turn prompt and return the completion.

        Raises:
            LLMError (or a subclass): on any failure — missing
            configuration, request failure, or an unusable response. Never
            lets a raw vendor SDK/HTTP exception escape.
        """
