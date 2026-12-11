"""
Autonomous Creation Mode persistence — `CreationProject` (A1) plus the
content plan and script produced by A2, the storyboard from A3, the
visual assets from A4, the narration from A5, and the composition
specification from A6.

Autonomous Creation Mode (the primary product path; see
docs/kids-shorts-workflow.md §4.1 and §9.2) starts from a topic/idea and,
over milestones A2-A6, generates a plan, script, scenes, visuals, narration,
and a composed 9:16 Short.

- A1 introduced `CreationProject` (the project record).
- A2 adds `ContentPlan` (the planned title/objective/hook) and
  `ScriptSection` (the ordered, kids-appropriate narration the script stage
  produces).
- A3 adds `Scene` (the ordered storyboard derived from the script). `Scene`
  stays independent of `VisualAsset` / `NarrationAsset` / `Composition`
  (A4+), and its `start_time`/`end_time` stay null until composition
  resolves them.
- A4 adds `VisualAsset` (the visual specification per scene, plus the asset a
  provider produced). Composition (A6) remains out of scope, so nothing here
  decides how a visual is placed in the final video.

Nothing in this module references an LLM, ffmpeg, TTS, or a file path.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class AgeTarget(str, enum.Enum):
    """
    Target audience bucket for generated content.

    The exact buckets are still an open question (docs/kids-shorts-workflow.md
    §12), so this set is deliberately small and provisional. Adding a bucket
    is adding a member here: `age_target` is stored as a plain string, so new
    buckets never require a schema migration.
    """

    PRESCHOOL = "preschool"                # roughly ages 3-5
    EARLY_ELEMENTARY = "early_elementary"  # roughly ages 6-8
    LATE_ELEMENTARY = "late_elementary"    # roughly ages 9-11


class SceneStatus(str, enum.Enum):
    """
    Lifecycle of a Scene (A3).

    A3 only ever produces PENDING: a scene is a storyboard entry with no
    generated media attached yet. `ASSETS_READY` belongs to A4/A5 (visual +
    narration assets) and is deliberately not set by A3.
    """

    PENDING = "pending"
    ASSETS_READY = "assets_ready"  # A4/A5 (not set by A3)
    FAILED = "failed"


class VisualAssetType(str, enum.Enum):
    """
    What kind of visual a VisualAsset represents (A4).

    Provider-neutral: a vendor implementation maps its own output onto one of
    these, so no vendor-specific types leak into the domain.
    """

    GENERATED_IMAGE = "generated_image"
    GENERATED_VIDEO = "generated_video"
    SELECTED_ASSET = "selected_asset"  # chosen from an existing library


class VisualAssetStatus(str, enum.Enum):
    """
    Lifecycle of a VisualAsset (A4).

    PENDING = the specification exists but no visual has been produced yet;
    READY = a provider returned a usable asset; FAILED = generation failed.
    """

    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class NarrationAssetStatus(str, enum.Enum):
    """
    Lifecycle of a NarrationAsset (A5).

    Mirrors VisualAssetStatus so the two parallel asset tracks behave
    consistently: PENDING = requested but no audio yet; READY = a provider
    returned usable audio (or an external reference); FAILED = generation
    failed.
    """

    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class CompositionStatus(str, enum.Enum):
    """
    Lifecycle of a Composition (A6).

    DRAFT = the composition specification has been built and persisted (A6's
    output) — a complete description of how to assemble the video, but no
    video exists yet. READY is reserved for a later stage and is never set by
    A6; FAILED = the composition could not be built.

    Composition (A6) ≠ Render (A7+): A6 produces data, never a media file.
    """

    DRAFT = "draft"
    READY = "ready"
    FAILED = "failed"


class CreationMode(str, enum.Enum):
    AUTONOMOUS = "autonomous"
    # Reserved for a future project originating from the Repurpose pipeline
    # (no code path produces this value in A1).
    REPURPOSE = "repurpose"


class CreationStatus(str, enum.Enum):
    """
    Lifecycle of a CreationProject.

    A single linear enum recording the furthest stage reached. A1 only ever
    produces DRAFT; later milestones set the rest as they complete.

    A4 (`assets`) and A5 (`narration`) are PARALLEL asset tracks: A4 consumes
    Scene[], A5 consumes ScriptSection[], so neither requires the other. A5 is
    therefore permitted from any state at or after scripting, while A4's
    allowed set deliberately still excludes NARRATION — A4 must never depend
    on narration existing. See NARRATION_ALLOWED_STATUSES /
    ASSETS_ALLOWED_STATUSES in app/pipeline/planning/service.py.
    """

    DRAFT = "draft"            # created; no generation stage has run yet
    PLANNING = "planning"      # A1 content planning (future)
    SCRIPTING = "scripting"    # A2
    SCENES = "scenes"          # A3
    ASSETS = "assets"          # A4 (visual assets; parallel with A5)
    COMPOSING = "composing"    # A6
    VALIDATING = "validating"  # shared spine
    RENDERING = "rendering"    # shared spine
    READY = "ready"            # shared spine
    NARRATION = "narration"    # A5 (narration assets; parallel with A4)
    FAILED = "failed"


class CreationProject(Base):
    __tablename__ = "creation_projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    topic: Mapped[str] = mapped_column(Text, nullable=False)

    # Stored as a plain string (AgeTarget.value), not a DB enum, so new age
    # buckets never require a migration. Validated in the creation service.
    age_target: Mapped[str] = mapped_column(
        String(32), nullable=False, default=AgeTarget.PRESCHOOL.value
    )

    mode: Mapped[CreationMode] = mapped_column(
        Enum(CreationMode), nullable=False, default=CreationMode.AUTONOMOUS
    )
    status: Mapped[CreationStatus] = mapped_column(
        Enum(CreationStatus), nullable=False, default=CreationStatus.DRAFT
    )

    # --- Reproducibility metadata: populated by the generation stages (A2+),
    # null in A1 since no LLM has been called yet. Same rationale as
    # Transcript.model_size/device and CandidateDetectionRun.llm_provider/model.
    llm_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(128), nullable=True)

    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    plan: Mapped["ContentPlan | None"] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        uselist=False,
    )
    sections: Mapped[list["ScriptSection"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ScriptSection.sequence",
    )
    scenes: Mapped[list["Scene"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="Scene.sequence",
    )
    visual_assets: Mapped[list["VisualAsset"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="VisualAsset.sequence",
    )
    narration_assets: Mapped[list["NarrationAsset"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="NarrationAsset.sequence",
    )
    # One current composition per project (unique FK); regenerating replaces it.
    composition: Mapped["Composition | None"] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        uselist=False,
    )

    def mark_failed(self, code: str, message: str) -> None:
        self.status = CreationStatus.FAILED
        self.error_code = code
        self.error_message = message


class ContentPlan(Base):
    """
    The content-planning stage's output for a project (A2).

    One per project (`project_id` is unique) — re-planning replaces it. This
    is the plan-level record the workflow document's `ScriptSection` does not
    cover: the working title, the learning objective, and the opening hook.
    """

    __tablename__ = "content_plans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("creation_projects.id"), nullable=False, unique=True, index=True
    )

    title: Mapped[str] = mapped_column(String(256), nullable=False)
    learning_objective: Mapped[str] = mapped_column(Text, nullable=False)
    hook: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project: Mapped["CreationProject"] = relationship(back_populates="plan")


class ScriptSection(Base):
    """
    One ordered section of a project's script (A2).

    Independent of the future Scene / VisualAsset / NarrationAsset models —
    a scene is not a script section (see docs/kids-shorts-workflow.md §5.5);
    A3 maps sections to scenes.
    """

    __tablename__ = "script_sections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("creation_projects.id"), nullable=False, index=True
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str] = mapped_column(String(256), nullable=False)
    narration: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    project: Mapped["CreationProject"] = relationship(back_populates="sections")

    # A5 (narration) is a collection, not one-to-one: a section can legitimately
    # end up with more than one narration asset (e.g. a re-take with a
    # different voice).
    narration_assets: Mapped[list["NarrationAsset"]] = relationship(
        back_populates="script_section",
        cascade="all, delete-orphan",
        order_by="NarrationAsset.sequence",
    )


class Scene(Base):
    """
    One ordered storyboard scene of a project's script (A3).

    A scene describes what a later production stage needs: the spoken
    narration for that beat and a brief of what is on screen. It holds no
    media — A3 generates no images, video, or audio, and creates no
    `VisualAsset`, `NarrationAsset`, or `Composition` records. `start_time` /
    `end_time` stay null here because absolute timing is resolved during
    composition (A6).

    A4 may attach `VisualAsset` rows to a scene; the relationship is a
    collection (not one-to-one) because a scene can legitimately end up with
    more than one visual asset.
    """

    __tablename__ = "scenes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("creation_projects.id"), nullable=False, index=True
    )
    # Which script section this scene was derived from, when the parser mapped
    # it to one. Null when a scene doesn't correspond to a single section.
    script_section_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("script_sections.id"), nullable=True, index=True
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    narration_text: Mapped[str] = mapped_column(Text, nullable=False)
    visual_brief: Mapped[str] = mapped_column(Text, nullable=False)

    # Resolved during composition (A6); unresolved/null in A3.
    start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_time: Mapped[float | None] = mapped_column(Float, nullable=True)

    status: Mapped[SceneStatus] = mapped_column(
        Enum(SceneStatus), nullable=False, default=SceneStatus.PENDING
    )

    project: Mapped["CreationProject"] = relationship(back_populates="scenes")

    visual_assets: Mapped[list["VisualAsset"]] = relationship(
        back_populates="scene",
        cascade="all, delete-orphan",
        order_by="VisualAsset.sequence",
    )


class VisualAsset(Base):
    """
    A visual asset specification and, once a provider is connected, the asset
    it produced (A4).

    Deliberately keeps three concepts separate (see
    docs/kids-shorts-workflow.md §15):
      - `Scene`            = what happens in the video (A3)
      - `visual_description` = what visual should be produced (A4, deterministic)
      - `VisualAsset`      = the actual/referenced visual (A4)
    Composition (A6) decides how these are placed in the final video.

    Provider-neutral: `provider` / `provider_asset_id` / `storage_key` are
    nullable and hold no vendor-specific structure. No external provider is
    required to exist for this record to be meaningful.
    """

    __tablename__ = "visual_assets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("creation_projects.id"), nullable=False, index=True
    )
    # A scene may end up with several visual assets, so this is nullable and
    # NOT unique.
    scene_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("scenes.id"), nullable=True, index=True
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    asset_type: Mapped[VisualAssetType] = mapped_column(
        Enum(VisualAssetType), nullable=False, default=VisualAssetType.GENERATED_IMAGE
    )
    status: Mapped[VisualAssetStatus] = mapped_column(
        Enum(VisualAssetStatus), nullable=False, default=VisualAssetStatus.PENDING
    )

    # The deterministic visual specification built from the scene.
    visual_description: Mapped[str] = mapped_column(Text, nullable=False)
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    aspect_ratio: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Provider metadata (all nullable until a provider is connected).
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_asset_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project: Mapped["CreationProject"] = relationship(back_populates="visual_assets")
    scene: Mapped["Scene"] = relationship(back_populates="visual_assets")


class NarrationAsset(Base):
    """
    The narration audio generated for one ScriptSection (A5).

    Parallel to `VisualAsset` (A4) and deliberately independent of it: A5
    consumes `ScriptSection[]`, A4 consumes `Scene[]`, and neither requires
    the other. Like A4, it keeps three concerns separate (§15 of
    docs/kids-shorts-workflow.md): the ScriptSection holds the authored
    narration text, `NarrationSpecification` describes how it should be
    spoken, and this row records the resulting audio (or an external
    reference to it).

    Provider-neutral: `provider` / `provider_asset_id` / `voice_id` are
    nullable strings with no vendor-specific structure, and `storage_key`
    stays null when a provider returns an external reference rather than bytes.
    A5 never touches FFmpeg and produces no subtitles.
    """

    __tablename__ = "narration_assets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("creation_projects.id"), nullable=False, index=True
    )
    # A section may end up with several narration assets, so this is nullable
    # and NOT unique.
    script_section_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("script_sections.id"), nullable=True, index=True
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[NarrationAssetStatus] = mapped_column(
        Enum(NarrationAssetStatus), nullable=False, default=NarrationAssetStatus.PENDING
    )

    # Provider metadata (all nullable until a provider is connected).
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_asset_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    voice_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    audio_format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sample_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channels: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)

    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project: Mapped["CreationProject"] = relationship(back_populates="narration_assets")
    script_section: Mapped["ScriptSection"] = relationship(back_populates="narration_assets")


class Composition(Base):
    """
    The composition specification for a project (A6).

    Composition ≠ Render: this row is a *description* of how the final vertical
    video should be assembled (canvas, duration, ordered segments). It never
    contains media and never produces a file — a later stage consumes this to
    actually render an MP4. No FFmpeg or vendor is involved in building it.

    Provider-neutral and renderer-neutral: geometry is plain integers, the
    timing/visual/narration sources are references (IDs), and `spec` is a
    serializable convenience view of the structured rows — never the only
    source of truth.

    One current composition per project (`project_id` is unique): regenerating
    replaces it rather than accumulating versions.
    """

    __tablename__ = "compositions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("creation_projects.id"), nullable=False, unique=True, index=True
    )

    status: Mapped[CompositionStatus] = mapped_column(
        Enum(CompositionStatus), nullable=False, default=CompositionStatus.DRAFT
    )

    # Canvas (reuses the A4 visual defaults; see §5.5 of the workflow doc).
    aspect_ratio: Mapped[str] = mapped_column(String(16), nullable=False, default="9:16")
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=1080)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=1920)
    fps: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)

    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    spec_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1")
    # Serializable view of the structured rows (JSON), for export/inspection.
    spec: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Reserved for a later music bed (§5.5). Never set by A6: A6 adds no music.
    background_audio_ref: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project: Mapped["CreationProject"] = relationship(back_populates="composition")
    segments: Mapped[list["CompositionSegment"]] = relationship(
        back_populates="composition",
        cascade="all, delete-orphan",
        order_by="CompositionSegment.sequence",
    )


class CompositionSegment(Base):
    """
    One ordered segment of a composition — exactly one Scene (A6).

    Holds only references (scene / visual asset / narration asset) and resolved
    timing/placement geometry: never any binary media.

    Scene → ScriptSection → NarrationAsset is resolved through the existing
    foreign keys (a Scene never shares an id with a NarrationAsset). Timing is
    deterministic and its provenance is recorded in `timing_source` so the
    distinction between script estimate, scene timing, and actual narration
    duration stays inspectable (A6 never uses the script estimate).
    """

    __tablename__ = "composition_segments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)

    composition_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("compositions.id"), nullable=False, index=True
    )
    scene_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("scenes.id"), nullable=True, index=True
    )

    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    # "narration" | "scene" | "fallback" — why this duration was chosen.
    timing_source: Mapped[str] = mapped_column(String(16), nullable=False)

    visual_asset_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("visual_assets.id"), nullable=True, index=True
    )
    narration_asset_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("narration_assets.id"), nullable=True, index=True
    )

    # Renderer-neutral placement of the visual inside the canvas (described
    # only — A6 never crops or resizes anything).
    x: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    y: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=1080)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=1920)
    fit_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="cover")

    # Deterministic simple cut between scenes; segment 0 has none.
    transition: Mapped[str] = mapped_column(String(16), nullable=False, default="cut")

    composition: Mapped["Composition"] = relationship(back_populates="segments")
