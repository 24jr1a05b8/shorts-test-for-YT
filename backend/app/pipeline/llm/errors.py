"""
Domain-specific exceptions for the LLM provider abstraction.

Mirrors app/pipeline/transcription/errors.py: every failure maps to a
specific, catchable exception so callers (CandidateDetector, the service
layer, the API) never have to handle a raw vendor SDK or HTTP client
exception directly.
"""
from __future__ import annotations


class LLMError(Exception):
    """Base class for all LLM-provider-related failures."""

    #: Machine-readable error code.
    code: str = "llm_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class LLMConfigurationError(LLMError):
    """No API key configured, or an unknown/unsupported provider name."""

    code = "llm_configuration_error"


class LLMRequestError(LLMError):
    """The HTTP request to the LLM provider failed (network error, timeout,
    or a non-2xx response)."""

    code = "llm_request_failed"


class LLMResponseError(LLMError):
    """The provider returned a 2xx response but its shape or content was
    unusable (empty completion, unexpected JSON structure)."""

    code = "llm_response_invalid"
