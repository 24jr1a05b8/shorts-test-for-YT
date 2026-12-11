"""
Domain-specific exceptions for the composition stage (A6).

Subclasses of the creation-domain base `CreationError`, matching the A2-A5
stages, so the API layer keeps a single `except` path.
"""
from __future__ import annotations

from app.pipeline.planning.errors import CreationError


class CompositionError(CreationError):
    """Base class for all A6 composition failures."""

    code = "composition_error"


class MissingVisualAssetError(CompositionError):
    """A scene has no usable (ready) visual asset to composite."""

    code = "composition_visual_asset_missing"


class MissingNarrationAssetError(CompositionError):
    """A scene could not resolve to a usable (ready) narration asset."""

    code = "composition_narration_missing"


class InvalidCompositionDataError(CompositionError):
    """The composition inputs are internally inconsistent (e.g. a segment with
    non-positive duration)."""

    code = "invalid_composition_data"