"""
Narration provider abstraction (A5).

Mirrors `LLMProvider` (app/pipeline/llm/provider.py) and A4's
`VisualAssetProvider`: the service depends only on this interface and the
plain dataclasses below, never on a vendor SDK or HTTP client.

No commercial TTS vendor is implemented or selected — that decision is still
open (docs/kids-shorts-workflow.md §12) — so the application runs with no
narration provider configured. Adding one later means implementing this one
method and a branch in `app/api/deps.get_narration_provider`; `NarrationAsset`,
the A5 service, and the API contracts stay untouched.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class NarrationRequest:
    """
    A provider-neutral request to narrate one script section.

    Carries the text to speak plus the normalized delivery configuration
    (language, voice reference, output format, sample rate, channels, and an
    optional speaking style hint).
    """

    sequence: int
    script_section_id: str | None
    text: str
    language: str
    age_target: str
    voice_id: str | None
    audio_format: str
    sample_rate: int
    channels: int
    speaking_style: str | None = None


@dataclass(frozen=True)
class NarrationResult:
    """
    A normalized provider result, regardless of which provider produced it.

    A provider may return inline `audio_bytes` (the service then persists them
    through the existing StorageBackend and records the resulting storage_key)
    and/or an external `provider_asset_id` reference (storage_key stays null).
    Duration is metadata only — A5 does not measure or convert audio.
    """

    provider: str = ""
    audio_bytes: bytes | None = None
    provider_asset_id: str | None = None
    storage_key: str | None = None
    duration_seconds: float | None = None
    voice_id: str | None = None
    audio_format: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    language: str | None = None


class NarrationProvider(ABC):
    @abstractmethod
    def generate(self, request: NarrationRequest) -> NarrationResult:
        """
        Produce narration audio for `request`.

        Raises:
            NarrationError (NarrationGenerationFailedError): on any failure.
            Never lets a raw vendor SDK/HTTP exception escape.
        """