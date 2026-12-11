"""
Domain-specific exceptions for the narration stage (A5).

Subclasses of the creation-domain base `CreationError`, matching the A2-A4
stages, so the API layer keeps a single `except` path.
"""
from __future__ import annotations

from app.pipeline.planning.errors import CreationError


class NarrationError(CreationError):
    """Base class for all A5 narration failures."""

    code = "narration_error"


class NarrationProviderConfigurationError(NarrationError):
    """No narration provider is configured (CLIPMINER_NARRATION_PROVIDER unset,
    or naming a provider with no implementation yet)."""

    code = "narration_provider_not_configured"


class NarrationGenerationFailedError(NarrationError):
    """The configured NarrationProvider failed for a script section."""

    code = "narration_generation_failed"


class InvalidNarrationResultError(NarrationError):
    """The provider returned something that isn't a usable, normalized
    NarrationResult."""

    code = "invalid_narration_result"


class NarrationStorageUnavailableError(NarrationError):
    """A provider returned inline audio bytes but no StorageBackend was
    available to persist them through."""

    code = "narration_storage_unavailable"