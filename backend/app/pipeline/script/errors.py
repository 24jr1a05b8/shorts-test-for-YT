"""
Domain-specific exceptions for the script-generation stage (A2).

Subclasses of the creation-domain base `CreationError` (defined in
app/pipeline/planning/errors.py), so the API layer keeps catching one base
type across all creation stages — the same shape as the
CandidateDetectionError hierarchy in app/pipeline/candidates/errors.py.
"""
from __future__ import annotations

from app.pipeline.planning.errors import CreationError


class ProjectNotPlannedError(CreationError):
    """Script generation was requested for a project that has no content
    plan yet."""

    code = "project_not_planned"


class ScriptGenerationFailedError(CreationError):
    """The configured LLMProvider failed (any LLMError subclass) while
    generating the script."""

    code = "script_generation_failed"


class InvalidScriptOutputError(CreationError):
    """The LLM's response was not usable as a script (not valid JSON, not a
    JSON object, no `sections` array, or no usable sections)."""

    code = "invalid_script_output"
