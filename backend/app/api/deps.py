from __future__ import annotations

from functools import lru_cache

from app.core.config import settings
from app.pipeline.llm.provider import LLMProvider
from app.pipeline.transcription.backend import TranscriptionBackend
from app.pipeline.narration.provider import NarrationProvider
from app.pipeline.visuals.provider import VisualAssetProvider
from app.storage.base import LocalStorageBackend, StorageBackend


@lru_cache
def get_storage() -> StorageBackend:
    settings.ensure_storage_dirs()
    return LocalStorageBackend(root=settings.storage_root)


@lru_cache
def get_transcription_backend() -> TranscriptionBackend:
    # Imported lazily inside the factory (not at module top) so importing
    # app.api.deps never forces a faster_whisper/ctranslate2 import for
    # requests that don't transcribe.
    from app.pipeline.transcription.faster_whisper_backend import FasterWhisperBackend

    settings.ensure_storage_dirs()
    return FasterWhisperBackend()


@lru_cache
def get_llm_provider() -> LLMProvider:
    """
    Factory for the configured `LLMProvider` (Phase 3). Only "anthropic" is
    implemented so far; add a new module + branch here for another vendor
    without touching CandidateDetector or the service layer.

    Raises:
        LLMConfigurationError: CLIPMINER_LLM_PROVIDER is unset ("none",
            the default) or names a provider with no implementation.
    """
    from app.pipeline.llm.errors import LLMConfigurationError

    if settings.llm_provider == "anthropic":
        from app.pipeline.llm.anthropic_provider import AnthropicLLMProvider

        return AnthropicLLMProvider(api_key=settings.llm_api_key, model=settings.llm_model)

    raise LLMConfigurationError(
        f"No LLM provider configured (CLIPMINER_LLM_PROVIDER={settings.llm_provider!r}). "
        "Set CLIPMINER_LLM_PROVIDER=anthropic and CLIPMINER_LLM_API_KEY to enable "
        "candidate detection."
    )


@lru_cache
def get_visual_asset_provider() -> VisualAssetProvider:
    """
    Factory for the configured `VisualAssetProvider` (A4). Mirrors
    `get_llm_provider()`: no vendor implementation is wired yet (the vendor
    choice is deliberately still open), so this raises a clean configuration
    error that the app-level handler in main.py turns into a 503.

    To add a vendor: add a module + a branch here — without touching
    CreationProjectService or any A4 domain code.

    Raises:
        VisualProviderConfigurationError: no provider is configured (or the
            configured name has no implementation).
    """
    from app.pipeline.visuals.errors import VisualProviderConfigurationError

    raise VisualProviderConfigurationError(
        f"No visual provider configured (CLIPMINER_VISUAL_PROVIDER={settings.visual_provider!r}). "
        "A concrete visual provider is not implemented yet; add one as a branch in "
        "app/api/deps.get_visual_asset_provider."
    )


@lru_cache
def get_narration_provider() -> NarrationProvider:
    """
    Factory for the configured `NarrationProvider` (A5). Same pattern as
    `get_llm_provider` / `get_visual_asset_provider`: no TTS vendor is
    implemented or selected yet (that choice is still open), so this raises a
    clean configuration error that main.py maps to a 503.

    To add a vendor: implement `NarrationProvider.generate` in a new module +
    add a branch here — without changing NarrationAsset, the A5 service, or
    the API contracts.

    Raises:
        NarrationProviderConfigurationError: no provider is configured (or the
            configured name has no implementation).
    """
    from app.pipeline.narration.errors import NarrationProviderConfigurationError

    raise NarrationProviderConfigurationError(
        f"No narration provider configured "
        f"(CLIPMINER_NARRATION_PROVIDER={settings.narration_provider!r}). "
        "A concrete TTS provider is not implemented yet; add one as a branch in "
        "app/api/deps.get_narration_provider."
    )
