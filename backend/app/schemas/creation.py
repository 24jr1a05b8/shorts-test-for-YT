from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.creation import (
    CompositionStatus,
    CreationMode,
    CreationStatus,
    NarrationAssetStatus,
    SceneStatus,
    VisualAssetStatus,
    VisualAssetType,
)


class CreationProjectCreateRequest(BaseModel):
    topic: str = Field(
        ...,
        max_length=500,
        description=(
            "The topic/idea the Short should be about, "
            "e.g. 'Why do rainbows have seven colors?'."
        ),
    )
    age_target: str | None = Field(
        default=None,
        max_length=32,
        description=(
            "Target audience bucket (e.g. 'preschool', 'early_elementary'). "
            "Defaults to the server's configured default (CLIPMINER_AGE_TARGET) "
            "when omitted."
        ),
    )


class CreationProjectResponse(BaseModel):
    id: str
    topic: str
    age_target: str
    mode: CreationMode
    status: CreationStatus
    llm_provider: str | None
    llm_model: str | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ContentPlanResponse(BaseModel):
    id: str
    project_id: str
    title: str
    learning_objective: str
    hook: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ScriptSectionResponse(BaseModel):
    id: str
    sequence: int
    heading: str
    narration: str
    estimated_seconds: float | None

    model_config = {"from_attributes": True}


class SceneResponse(BaseModel):
    id: str
    sequence: int
    script_section_id: str | None
    narration_text: str
    visual_brief: str
    # Resolved during composition (A6); null in A3.
    start_time: float | None
    end_time: float | None
    status: SceneStatus

    model_config = {"from_attributes": True}


class VisualAssetResponse(BaseModel):
    """An A4 visual asset.

    Exposes only provider-neutral fields — never credentials or any internal
    provider implementation detail.
    """

    id: str
    sequence: int
    scene_id: str | None
    asset_type: VisualAssetType
    status: VisualAssetStatus
    visual_description: str
    prompt: str | None
    aspect_ratio: str | None
    provider: str | None
    provider_asset_id: str | None
    storage_key: str | None
    width: int | None
    height: int | None
    duration_seconds: float | None

    model_config = {"from_attributes": True}


class CompositionSegmentResponse(BaseModel):
    """One ordered segment of a composition (A6) — references only, no media."""

    id: str
    sequence: int
    scene_id: str | None
    start_time: float
    end_time: float
    duration_seconds: float
    timing_source: str
    visual_asset_id: str | None
    narration_asset_id: str | None
    x: int
    y: int
    width: int
    height: int
    fit_mode: str
    transition: str

    model_config = {"from_attributes": True}


class CompositionResponse(BaseModel):
    """A composition specification: how the video *would* be assembled.

    A6 produces this data only — no video file, no FFmpeg, no rendering.
    """

    id: str
    project_id: str
    status: CompositionStatus
    aspect_ratio: str
    width: int
    height: int
    fps: float
    duration_seconds: float
    spec_version: str
    background_audio_ref: str | None
    created_at: datetime
    updated_at: datetime
    segments: list[CompositionSegmentResponse] = []

    model_config = {"from_attributes": True}


class NarrationAssetResponse(BaseModel):
    """An A5 narration asset — provider-neutral, never any credential."""

    id: str
    sequence: int
    script_section_id: str | None
    status: NarrationAssetStatus
    provider: str | None
    provider_asset_id: str | None
    storage_key: str | None
    voice_id: str | None
    duration_seconds: float | None
    audio_format: str | None
    sample_rate: int | None
    channels: int | None
    language: str | None

    model_config = {"from_attributes": True}


class CreationProjectDetailResponse(CreationProjectResponse):
    """
    A project plus its generated artifacts, returned by the stage endpoints:
    plan, script sections, storyboard, visual assets, narration assets, and
    the A6 composition. Each is null/empty until the corresponding stage has
    run.
    """

    plan: ContentPlanResponse | None = None
    sections: list[ScriptSectionResponse] = []
    scenes: list[SceneResponse] = []
    visual_assets: list[VisualAssetResponse] = []
    narration_assets: list[NarrationAssetResponse] = []
    composition: CompositionResponse | None = None
