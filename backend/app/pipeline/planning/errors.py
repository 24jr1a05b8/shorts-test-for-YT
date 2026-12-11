"""
Domain-specific exceptions for the creation domain (Autonomous Creation
Mode, A1-A2).

Same rule as the other pipeline stages (app/pipeline/ingestion/errors.py,
.../transcription/errors.py, .../candidates/errors.py): every failure maps
to a specific, user-facing reason with a stable `code`, so the service and
API layers never have to guess what went wrong or leak a raw exception.
"""
from __future__ import annotations


class CreationError(Exception):
    """Base class for all creation-domain failures."""

    code: str = "creation_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class InvalidTopicError(CreationError):
    """A creation project was requested with a missing or blank topic."""

    code = "invalid_topic"


class UnknownAgeTargetError(CreationError):
    """The requested age_target is not one of the known AgeTarget buckets."""

    code = "unknown_age_target"


class ProjectNotFoundError(CreationError):
    """No CreationProject exists with the requested id."""

    code = "project_not_found"


class InvalidProjectStateError(CreationError):
    """A creation stage was requested from a project status that doesn't
    allow it (e.g. planning a project that has already moved past scripting)."""

    code = "invalid_project_state"


class PlanGenerationFailedError(CreationError):
    """The configured LLMProvider failed (any LLMError subclass) while
    generating a content plan."""

    code = "plan_generation_failed"


class InvalidPlanOutputError(CreationError):
    """The LLM's response was not usable as a content plan (not valid JSON,
    not a JSON object, or missing/blank required fields)."""

    code = "invalid_plan_output"
