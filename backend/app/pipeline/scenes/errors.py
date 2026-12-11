"""
Domain-specific exceptions for the scene-breakdown stage (A3).

Subclasses of the creation-domain base `CreationError` (defined in
app/pipeline/planning/errors.py), matching the A2 script stage: one base type
for the whole creation domain so the API layer keeps a single `except` path.
"""
from __future__ import annotations

from app.pipeline.planning.errors import CreationError


class ProjectNotScriptedError(CreationError):
    """Scene generation was requested for a project that has no script yet."""

    code = "project_not_scripted"


class SceneGenerationFailedError(CreationError):
    """The configured LLMProvider failed (any LLMError subclass) while
    generating the storyboard."""

    code = "scene_generation_failed"


class InvalidSceneOutputError(CreationError):
    """The LLM's response was not usable as a storyboard (not valid JSON, not
    a JSON object, no `scenes` array, or no usable scene)."""

    code = "invalid_scene_output"
