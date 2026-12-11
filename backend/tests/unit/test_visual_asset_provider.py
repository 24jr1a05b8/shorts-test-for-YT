from __future__ import annotations

import pytest

from app.models.creation import VisualAssetType
from app.pipeline.visuals.errors import VisualGenerationFailedError
from app.pipeline.visuals.provider import (
    VisualAssetProvider,
    VisualAssetRequest,
    VisualAssetResult,
)

REQUEST = VisualAssetRequest(
    sequence=0,
    scene_id="scene-1",
    topic="Why do rainbows have seven colors?",
    age_target="preschool",
    title="Rainbow Colors",
    learning_objective="Why seven colors.",
    hook="Have you ever seen a rainbow?",
    narration_text="Look up!",
    visual_brief="A bright sky after rain.",
    visual_description="Scene 1 of a children's short video...",
    aspect_ratio="9:16",
    width=1080,
    height=1920,
)


class _FakeProvider(VisualAssetProvider):
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.captured: list[VisualAssetRequest] = []

    def generate(self, request: VisualAssetRequest) -> VisualAssetResult:
        self.captured.append(request)
        if self._error is not None:
            raise self._error
        return self._result


def test_provider_success_returns_normalized_result():
    provider = _FakeProvider(
        result=VisualAssetResult(
            asset_type=VisualAssetType.GENERATED_IMAGE,
            provider="fake",
            provider_asset_id="asset-123",
            storage_key="visuals/asset-123.png",
            width=1080,
            height=1920,
        )
    )

    result = provider.generate(REQUEST)

    assert result.provider == "fake"
    assert result.provider_asset_id == "asset-123"
    assert result.storage_key == "visuals/asset-123.png"
    assert result.asset_type == VisualAssetType.GENERATED_IMAGE
    assert result.duration_seconds is None
    assert provider.captured[0] is REQUEST


def test_provider_result_defaults_are_provider_neutral():
    result = VisualAssetResult()

    assert result.asset_type == VisualAssetType.GENERATED_IMAGE
    assert result.provider == ""
    assert result.provider_asset_id is None
    assert result.storage_key is None
    assert result.width is None and result.height is None
    assert result.duration_seconds is None


def test_provider_can_return_video_asset_type():
    result = VisualAssetResult(
        asset_type=VisualAssetType.GENERATED_VIDEO,
        provider="fake",
        duration_seconds=4.0,
    )

    assert result.asset_type == VisualAssetType.GENERATED_VIDEO
    assert result.duration_seconds == 4.0


def test_provider_failure_propagates_domain_error():
    provider = _FakeProvider(error=VisualGenerationFailedError("provider down"))

    with pytest.raises(VisualGenerationFailedError) as exc_info:
        provider.generate(REQUEST)

    assert exc_info.value.code == "visual_generation_failed"


def test_visual_asset_provider_is_abstract():
    with pytest.raises(TypeError):
        VisualAssetProvider()  # type: ignore[abstract]


def test_request_carries_full_context_and_no_credentials():
    fields = VisualAssetRequest.__dataclass_fields__

    assert {"topic", "age_target", "visual_description", "aspect_ratio"} <= set(fields)
    # Provider-neutral: no vendor/credential fields on the request.
    assert not any("key" in name.lower() or "token" in name.lower() for name in fields)
    assert not any("secret" in name.lower() for name in VisualAssetResult.__dataclass_fields__)