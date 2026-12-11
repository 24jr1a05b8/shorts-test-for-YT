"""
Domain-specific exceptions for the visual-asset stage (A4).

Subclasses of the creation-domain base `CreationError` (defined in
app/pipeline/planning/errors.py), matching the A2/A3 stages: one base type for
the whole creation domain so the API layer keeps a single `except` path.
"""
from __future__ import annotations

from app.pipeline.planning.errors import CreationError


class VisualAssetError(CreationError):
    """Base class for all A4 visual-asset failures."""

    code = "visual_asset_error"


class ProjectNotScenesError(VisualAssetError):
    """Visual-asset generation was requested for a project with no scenes yet."""

    code = "project_not_scenes"


class VisualProviderConfigurationError(VisualAssetError):
    """No visual provider is configured (CLIPMINER_VISUAL_PROVIDER unset, or
    naming a provider with no implementation yet)."""

    code = "visual_provider_not_configured"


class VisualGenerationFailedError(VisualAssetError):
    """The configured VisualAssetProvider failed for a scene."""

    code = "visual_generation_failed"


class InvalidVisualAssetResultError(VisualAssetError):
    """The provider returned something that isn't a usable, normalized
    VisualAssetResult."""

    code = "invalid_visual_asset_result"