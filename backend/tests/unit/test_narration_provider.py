from __future__ import annotations

import pytest

from app.pipeline.narration.errors import NarrationGenerationFailedError
from app.pipeline.narration.provider import (
    NarrationProvider,
    NarrationRequest,
    NarrationResult,
)

REQUEST = NarrationRequest(
    sequence=0,
    script_section_id="section-1",
    text="Look up!",
    language="en",
    age_target="preschool",
    voice_id="kids_preschool_soft",
    audio_format="wav",
    sample_rate=48000,
    channels=1,
    speaking_style="warm, gentle, unhurried",
)


class _FakeProvider(NarrationProvider):
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.captured: list[NarrationRequest] = []

    def generate(self, request: NarrationRequest) -> NarrationResult:
        self.captured.append(request)
        if self._error is not None:
            raise self._error
        return self._result


def test_provider_success_returns_normalized_result():
    provider = _FakeProvider(
        result=NarrationResult(
            provider="fake",
            provider_asset_id="audio-123",
            duration_seconds=2.5,
            voice_id="kids_preschool_soft",
            audio_format="wav",
            sample_rate=48000,
            channels=1,
            language="en",
        )
    )

    result = provider.generate(REQUEST)

    assert result.provider == "fake"
    assert result.provider_asset_id == "audio-123"
    assert result.duration_seconds == 2.5
    assert result.audio_format == "wav"
    assert result.sample_rate == 48000
    assert result.channels == 1
    assert result.language == "en"
    assert provider.captured[0] is REQUEST


def test_provider_may_return_inline_bytes():
    result = NarrationResult(provider="fake", audio_bytes=b"RIFFfake", duration_seconds=1.0)

    assert result.audio_bytes == b"RIFFfake"
    assert result.storage_key is None  # service decides where bytes go


def test_provider_may_return_external_reference_only():
    result = NarrationResult(provider="fake", provider_asset_id="remote-abc")

    assert result.provider_asset_id == "remote-abc"
    assert result.audio_bytes is None
    assert result.storage_key is None


def test_result_defaults_are_provider_neutral():
    result = NarrationResult()

    assert result.provider == ""
    assert result.audio_bytes is None
    assert result.provider_asset_id is None
    assert result.storage_key is None
    assert result.duration_seconds is None
    assert result.voice_id is None
    assert result.audio_format is None
    assert result.sample_rate is None and result.channels is None
    assert result.language is None


def test_provider_failure_propagates_domain_error():
    provider = _FakeProvider(error=NarrationGenerationFailedError("tts down"))

    with pytest.raises(NarrationGenerationFailedError) as exc_info:
        provider.generate(REQUEST)

    assert exc_info.value.code == "narration_generation_failed"


def test_narration_provider_is_abstract():
    with pytest.raises(TypeError):
        NarrationProvider()  # type: ignore[abstract]


def test_request_carries_delivery_config_and_no_vendor_credentials():
    fields = set(NarrationRequest.__dataclass_fields__)

    assert {"text", "language", "age_target", "voice_id", "audio_format",
            "sample_rate", "channels", "speaking_style"} <= fields
    # No vendor/credential leakage.
    assert not any("key" in n.lower() or "token" in n.lower() or "secret" in n.lower()
                   for n in fields)
    assert not any("secret" in n.lower() for n in NarrationResult.__dataclass_fields__)