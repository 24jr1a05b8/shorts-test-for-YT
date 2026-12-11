"""
Creation-domain service (A1 foundation + A2 planning/script stages).

Orchestrates the `CreationProject` lifecycle. This is the single entry point
the API layer and the dev CLIs call; the routers hold no creation logic
(mirrors IngestionService / TranscriptionService / CandidateDetectionService).

- A1: create a project from a topic and read it back.
- A2: run content planning and script generation (via an injected
  `ContentPlanner` / `ScriptWriter`) and persist `ContentPlan` /
  `ScriptSection` rows.

Still out of scope here: scenes, visuals, TTS, composition, validation,
render, publishing.
"""
from __future__ import annotations

from io import BytesIO

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.creation import (
    AgeTarget,
    ContentPlan,
    CreationMode,
    CreationProject,
    CreationStatus,
    NarrationAsset,
    NarrationAssetStatus,
    Scene,
    SceneStatus,
    ScriptSection,
    VisualAsset,
    VisualAssetStatus,
)
from app.pipeline.planning.errors import (
    CreationError,
    InvalidProjectStateError,
    InvalidTopicError,
    ProjectNotFoundError,
    UnknownAgeTargetError,
)
from app.pipeline.planning.planner import ContentPlanner, PlanningInput
from app.pipeline.scenes.errors import ProjectNotScriptedError
from app.pipeline.scenes.parser import SceneInput, SceneParser, ScriptSectionInput
from app.pipeline.script.errors import ProjectNotPlannedError
from app.pipeline.script.writer import ScriptInput, ScriptWriter
from app.pipeline.visuals.errors import (
    InvalidVisualAssetResultError,
    ProjectNotScenesError,
    VisualAssetError,
    VisualGenerationFailedError,
    VisualProviderConfigurationError,
)
from app.pipeline.visuals.provider import VisualAssetProvider, VisualAssetRequest, VisualAssetResult
from app.pipeline.visuals.spec import build_visual_spec
from app.pipeline.narration.errors import (
    InvalidNarrationResultError,
    NarrationError,
    NarrationGenerationFailedError,
    NarrationProviderConfigurationError,
    NarrationStorageUnavailableError,
)
from app.pipeline.narration.provider import (
    NarrationProvider,
    NarrationRequest,
    NarrationResult,
)
from app.pipeline.narration.spec import build_narration_spec
from app.storage.base import StorageBackend

logger = get_logger(__name__)

# Which project statuses each stage may start from. A stage must leave the
# project in a truthful state, so these are deliberately narrow: planning is
# allowed before scene generation begins; scripting always additionally
# requires an existing plan (checked separately).
PLAN_ALLOWED_STATUSES = frozenset(
    {CreationStatus.DRAFT, CreationStatus.PLANNING, CreationStatus.SCRIPTING, CreationStatus.FAILED}
)
SCRIPT_ALLOWED_STATUSES = frozenset(
    {CreationStatus.PLANNING, CreationStatus.SCRIPTING, CreationStatus.FAILED}
)
SCENES_ALLOWED_STATUSES = frozenset(
    {CreationStatus.SCRIPTING, CreationStatus.SCENES, CreationStatus.FAILED}
)
ASSETS_ALLOWED_STATUSES = frozenset(
    {CreationStatus.SCENES, CreationStatus.ASSETS, CreationStatus.FAILED}
)
# Visual-asset failures are caught internally (project marked FAILED), so the
# catch clause must NOT include VisualProviderConfigurationError — that one is
# raised before the try block and propagates as a configuration error.
VISUAL_ASSET_STAGE_ERRORS = (
    ProjectNotScenesError,
    VisualGenerationFailedError,
    InvalidVisualAssetResultError,
)

# A5 is a PARALLEL asset track to A4: it consumes ScriptSection[], not
# Scene[], so it must be permitted from any state at or after scripting — it
# never requires visual assets to exist. A4's ASSETS_ALLOWED_STATUSES
# deliberately still excludes NARRATION, so A4 never depends on narration.
NARRATION_ALLOWED_STATUSES = frozenset(
    {
        CreationStatus.SCRIPTING,
        CreationStatus.SCENES,
        CreationStatus.ASSETS,
        CreationStatus.NARRATION,
        CreationStatus.FAILED,
    }
)
# Caught internally (project marked FAILED) so a generation failure doesn't
# look like success. NarrationProviderConfigurationError is raised BEFORE the
# try block and propagates as a configuration error, like the other stages.
NARRATION_STAGE_ERRORS = (
    NarrationGenerationFailedError,
    InvalidNarrationResultError,
    NarrationStorageUnavailableError,
)


class CreationProjectService:
    def __init__(self, session: Session, storage: StorageBackend | None = None):
        self.session = session
        # Optional: only A5 needs it, and only when a provider returns inline
        # audio bytes. Existing A1-A4 callers construct the service with just
        # a session, so this stays optional/backward compatible.
        self.storage = storage

    def create_project(
        self,
        topic: str,
        age_target: str | None = None,
        mode: CreationMode = CreationMode.AUTONOMOUS,
    ) -> CreationProject:
        """
        Create and persist a new CreationProject from a topic/idea.

        The project is created in CreationStatus.DRAFT: A1 records only that
        the project exists and is awaiting content planning — no downstream
        stage has run.

        Raises:
            InvalidTopicError: topic is missing or blank.
            UnknownAgeTargetError: age_target isn't a known AgeTarget bucket
                (when omitted, settings.default_age_target is used).
        """
        normalized_topic = (topic or "").strip()
        if not normalized_topic:
            raise InvalidTopicError("A creation project requires a non-empty topic.")

        resolved_age_target = self._resolve_age_target(age_target)

        project = CreationProject(
            topic=normalized_topic,
            age_target=resolved_age_target.value,
            mode=mode,
            status=CreationStatus.DRAFT,
        )
        self.session.add(project)
        self.session.commit()
        self.session.refresh(project)

        logger.info(
            "Created creation project %s (age_target=%s, mode=%s, status=%s)",
            project.id,
            project.age_target,
            project.mode.value,
            project.status.value,
        )
        return project

    def get_project(self, project_id: str) -> CreationProject:
        """
        Fetch a CreationProject by id.

        Raises:
            ProjectNotFoundError: no project with that id.
        """
        project = self.session.get(CreationProject, project_id)
        if project is None:
            raise ProjectNotFoundError(f"No creation project with id '{project_id}'.")
        return project

    def list_projects(self) -> list[CreationProject]:
        """Return all creation projects, newest first."""
        return (
            self.session.query(CreationProject)
            .order_by(CreationProject.created_at.desc(), CreationProject.id.desc())
            .all()
        )

    def generate_plan(self, project_id: str, planner: ContentPlanner) -> CreationProject:
        """
        Run content planning for `project_id` and persist its `ContentPlan`.

        Allowed from DRAFT / PLANNING / SCRIPTING / FAILED. Regenerating a plan
        replaces the existing one and clears any existing script (a script is
        derived from a plan, so a new plan invalidates it). On success the
        status is PLANNING (planning done, script not yet generated); on a
        planning failure the project is marked FAILED.

        Raises:
            ProjectNotFoundError: no such project.
            InvalidProjectStateError: the project has moved past the stages
                that allow (re)planning.
        """
        project = self.get_project(project_id)
        self._require_status(project, PLAN_ALLOWED_STATUSES, "plan")

        project.status = CreationStatus.PLANNING
        project.error_code = None
        project.error_message = None
        project.plan = None
        project.sections.clear()
        self.session.flush()

        try:
            result = planner.plan(
                PlanningInput(topic=project.topic, age_target=project.age_target)
            )
            project.plan = ContentPlan(
                project_id=project.id,
                title=result.title,
                learning_objective=result.learning_objective,
                hook=result.hook,
            )
            project.llm_provider = result.provider or None
            project.llm_model = result.model or None
            project.status = CreationStatus.PLANNING
        except CreationError as exc:
            logger.warning("Content planning failed for project %s: %s", project.id, exc)
            project.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        self.session.refresh(project)
        return project

    def generate_script(self, project_id: str, writer: ScriptWriter) -> CreationProject:
        """
        Run script generation for `project_id` and persist its `ScriptSection`s.

        Requires an existing `ContentPlan` (run `plan` first). Allowed from
        PLANNING / SCRIPTING / FAILED. Regenerating replaces existing sections.
        On success the status is SCRIPTING — a script exists but nothing
        downstream has run, so the project is NOT marked ready/complete. On a
        script failure the project is marked FAILED.

        Raises:
            ProjectNotFoundError: no such project.
            ProjectNotPlannedError: the project has no content plan yet.
            InvalidProjectStateError: the status doesn't allow scripting.
        """
        project = self.get_project(project_id)
        plan = self._get_plan(project)
        self._require_status(project, SCRIPT_ALLOWED_STATUSES, "script")

        project.status = CreationStatus.SCRIPTING
        project.error_code = None
        project.error_message = None
        project.sections.clear()
        self.session.flush()

        try:
            result = writer.write(
                ScriptInput(
                    topic=project.topic,
                    age_target=project.age_target,
                    title=plan.title,
                    learning_objective=plan.learning_objective,
                    hook=plan.hook,
                )
            )
            for index, section in enumerate(result.sections):
                project.sections.append(
                    ScriptSection(
                        project_id=project.id,
                        sequence=index,
                        heading=section.heading,
                        narration=section.narration,
                        estimated_seconds=section.estimated_seconds,
                    )
                )
            project.llm_provider = result.provider or None
            project.llm_model = result.model or None
            project.status = CreationStatus.SCRIPTING
        except CreationError as exc:
            logger.warning("Script generation failed for project %s: %s", project.id, exc)
            project.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        self.session.refresh(project)
        return project

    def generate_scenes(self, project_id: str, parser: SceneParser) -> CreationProject:
        """
        Run scene breakdown for `project_id` and persist its `Scene` rows (A3).

        Requires a script to exist (run `script` first). Allowed from
        SCRIPTING / SCENES / FAILED. Regenerating replaces existing scenes. On
        success the status is SCENES — a storyboard exists but no media has been
        generated, so the project is NOT marked ready and no A4/A5/A6 state is
        entered. On failure the project is marked FAILED.

        Scene count is bounded by settings.scene_max_count
        (CLIPMINER_SCENE_MAX_COUNT); excess scenes are dropped deterministically
        keeping the first N, with a warning. An estimated total duration above
        settings.scene_max_duration_seconds is logged as an advisory only —
        final timing is settled during composition (A6).

        Raises:
            ProjectNotFoundError: no such project.
            ProjectNotScriptedError: the project has no script sections yet.
            InvalidProjectStateError: the status doesn't allow scene breakdown.
        """
        project = self.get_project(project_id)
        sections = self._get_sections(project)
        self._require_status(project, SCENES_ALLOWED_STATUSES, "scenes")

        project.status = CreationStatus.SCENES
        project.error_code = None
        project.error_message = None
        project.scenes.clear()
        self.session.flush()

        try:
            plan = self._get_plan(project)
            result = parser.parse(
                SceneInput(
                    topic=project.topic,
                    age_target=project.age_target,
                    title=plan.title,
                    learning_objective=plan.learning_objective,
                    hook=plan.hook,
                    script_sections=[
                        ScriptSectionInput(
                            sequence=s.sequence,
                            heading=s.heading,
                            narration=s.narration,
                            estimated_seconds=s.estimated_seconds,
                        )
                        for s in sections
                    ],
                )
            )

            max_count = settings.scene_max_count
            parsed = result.scenes
            if max_count > 0 and len(parsed) > max_count:
                logger.warning(
                    "Scene parser returned %d scene(s); keeping the first %d "
                    "(CLIPMINER_SCENE_MAX_COUNT=%d).",
                    len(parsed),
                    max_count,
                    max_count,
                )
                parsed = parsed[:max_count]

            estimated_total = sum(
                s.estimated_seconds for s in sections if s.estimated_seconds
            )
            if estimated_total and estimated_total > settings.scene_max_duration_seconds:
                logger.warning(
                    "Script estimates %.1fs of narration across %d section(s), above "
                    "CLIPMINER_SCENE_MAX_DURATION_SECONDS=%.1fs (advisory only; timing "
                    "is settled during composition).",
                    estimated_total,
                    len(sections),
                    settings.scene_max_duration_seconds,
                )

            section_ids_by_sequence = {s.sequence: s.id for s in sections}
            for index, scene in enumerate(parsed):
                project.scenes.append(
                    Scene(
                        project_id=project.id,
                        script_section_id=section_ids_by_sequence.get(
                            scene.script_section_sequence
                        ),
                        sequence=index,
                        narration_text=scene.narration_text,
                        visual_brief=scene.visual_brief,
                        start_time=None,
                        end_time=None,
                        status=SceneStatus.PENDING,
                    )
                )
            project.llm_provider = result.provider or None
            project.llm_model = result.model or None
            project.status = CreationStatus.SCENES
        except CreationError as exc:
            logger.warning("Scene breakdown failed for project %s: %s", project.id, exc)
            project.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        self.session.refresh(project)
        return project

    def generate_visual_assets(
        self, project_id: str, provider: VisualAssetProvider | None
    ) -> CreationProject:
        """
        Build a visual asset for every scene of `project_id` (A4).

        Requires scenes to exist (run `scenes` first) and a configured
        `VisualAssetProvider`. Allowed from SCENES / ASSETS / FAILED;
        regenerating replaces existing assets.

        One asset is produced per scene, in scene-sequence order (deterministic
        and simple by design). On success the status is ASSETS — visuals exist
        but nothing has been composed, validated, or rendered, so the project
        is NOT marked ready and never enters an A5/A6 state.

        Failure semantics match A2/A3: any provider failure marks the project
        FAILED and persists NO assets (partial success is never reported as
        success).

        Raises:
            ProjectNotFoundError: no such project.
            ProjectNotScenesError: the project has no scenes yet.
            VisualProviderConfigurationError: no provider was supplied.
            InvalidProjectStateError: the status doesn't allow asset generation.
        """
        project = self.get_project(project_id)
        scenes = self._get_scenes(project)
        self._require_status(project, ASSETS_ALLOWED_STATUSES, "assets")

        if provider is None:
            raise VisualProviderConfigurationError(
                "No VisualAssetProvider was supplied for asset generation."
            )

        project.status = CreationStatus.ASSETS
        project.error_code = None
        project.error_message = None
        project.visual_assets.clear()
        self.session.flush()

        try:
            plan = self._get_plan(project)
            # Build every asset in memory first: if any scene fails we persist
            # nothing, so the project is never left partially successful.
            built: list[VisualAsset] = []
            for index, scene in enumerate(scenes):
                spec = build_visual_spec(
                    sequence=index,
                    scene_id=scene.id,
                    topic=project.topic,
                    age_target=project.age_target,
                    title=plan.title,
                    learning_objective=plan.learning_objective,
                    hook=plan.hook,
                    narration_text=scene.narration_text,
                    visual_brief=scene.visual_brief,
                    aspect_ratio=settings.visual_aspect_ratio,
                    width=settings.visual_width,
                    height=settings.visual_height,
                )
                result = self._call_provider(
                    provider,
                    VisualAssetRequest(
                        sequence=index,
                        scene_id=scene.id,
                        topic=project.topic,
                        age_target=project.age_target,
                        title=plan.title,
                        learning_objective=plan.learning_objective,
                        hook=plan.hook,
                        narration_text=spec.narration_text,
                        visual_brief=scene.visual_brief,
                        visual_description=spec.visual_description,
                        aspect_ratio=spec.aspect_ratio,
                        width=spec.width,
                        height=spec.height,
                    ),
                )
                built.append(
                    VisualAsset(
                        project_id=project.id,
                        scene_id=scene.id,
                        sequence=index,
                        asset_type=result.asset_type,
                        status=VisualAssetStatus.READY,
                        visual_description=spec.visual_description,
                        prompt=spec.visual_description,
                        aspect_ratio=spec.aspect_ratio,
                        provider=result.provider or None,
                        provider_asset_id=result.provider_asset_id,
                        storage_key=result.storage_key,
                        width=result.width,
                        height=result.height,
                        duration_seconds=result.duration_seconds,
                    )
                )

            for asset in built:
                project.visual_assets.append(asset)
            project.status = CreationStatus.ASSETS
        except VISUAL_ASSET_STAGE_ERRORS as exc:
            logger.warning("Visual asset generation failed for project %s: %s", project.id, exc)
            project.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        self.session.refresh(project)
        return project

    @staticmethod
    def _call_provider(
        provider: VisualAssetProvider, request: VisualAssetRequest
    ) -> VisualAssetResult:
        """
        Call the provider and normalize its result.

        Wraps any VisualAssetError raised by the provider, and rejects a
        result that isn't a usable VisualAssetResult (never a raw vendor
        exception escaping the domain).
        """
        try:
            result = provider.generate(request)
        except VisualAssetError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise VisualGenerationFailedError(
                f"Visual provider raised an unexpected error: {exc}"
            ) from exc

        if not isinstance(result, VisualAssetResult):
            raise InvalidVisualAssetResultError(
                "Visual provider returned "
                f"{type(result).__name__}, expected a VisualAssetResult."
            )
        return result

    def generate_narration(
        self,
        project_id: str,
        provider: NarrationProvider | None,
        storage: StorageBackend | None = None,
    ) -> CreationProject:
        """
        Generate narration audio for every ScriptSection of `project_id` (A5).

        Parallel to A4: consumes ScriptSection[] and requires only that a script
        exists — it never requires visual assets, and A4 never requires
        narration. Allowed from SCRIPTING / SCENES / ASSETS / NARRATION /
        FAILED; regenerating replaces existing narration assets.

        One asset per ScriptSection, in section-sequence order (deterministic
        and simple by design). On success the status is NARRATION — audio
        exists but nothing has been composed, validated, or rendered, so the
        project is NOT marked ready and never enters an A6 state.

        Failure semantics match A2-A4: audio is generated and normalized first
        and persisted only if EVERY section succeeds, so a partial failure
        marks the project FAILED and persists nothing.

        No FFmpeg is used, no subtitles are produced, and no music/SFX are
        involved. This is not the Kids Safety Validation stage.

        Raises:
            ProjectNotFoundError: no such project.
            ProjectNotScriptedError: the project has no script sections yet.
            NarrationProviderConfigurationError: no provider was supplied.
            InvalidProjectStateError: status doesn't allow narration.
        """
        project = self.get_project(project_id)
        sections = self._get_sections(project)
        self._require_status(project, NARRATION_ALLOWED_STATUSES, "narration")

        if provider is None:
            raise NarrationProviderConfigurationError(
                "No NarrationProvider was supplied for narration generation."
            )

        active_storage = storage or self.storage

        project.status = CreationStatus.NARRATION
        project.error_code = None
        project.error_message = None
        project.narration_assets.clear()
        self.session.flush()

        try:
            # Build everything first: if any section fails we persist nothing.
            built: list[NarrationAsset] = []
            for index, section in enumerate(sections):
                spec = build_narration_spec(
                    sequence=index,
                    script_section_id=section.id,
                    text=section.narration,
                    age_target=project.age_target,
                    language=settings.narration_language,
                    configured_voice=settings.narration_voice or None,
                    audio_format=settings.narration_format,
                    sample_rate=settings.narration_sample_rate,
                    channels=settings.narration_channels,
                )
                result = self._call_narration_provider(
                    provider,
                    NarrationRequest(
                        sequence=spec.sequence,
                        script_section_id=spec.script_section_id,
                        text=spec.text,
                        language=spec.language,
                        age_target=spec.age_target,
                        voice_id=spec.voice_id,
                        audio_format=spec.audio_format,
                        sample_rate=spec.sample_rate,
                        channels=spec.channels,
                        speaking_style=spec.speaking_style,
                    ),
                )

                audio_format = result.audio_format or spec.audio_format
                storage_key = self._persist_narration_bytes(
                    active_storage, project.id, index, audio_format, result.audio_bytes
                )
                built.append(
                    NarrationAsset(
                        project_id=project.id,
                        script_section_id=section.id,
                        sequence=index,
                        status=NarrationAssetStatus.READY,
                        provider=result.provider or None,
                        provider_asset_id=result.provider_asset_id,
                        storage_key=storage_key,
                        voice_id=result.voice_id or spec.voice_id,
                        duration_seconds=result.duration_seconds,
                        audio_format=audio_format,
                        sample_rate=result.sample_rate or spec.sample_rate,
                        channels=result.channels or spec.channels,
                        language=result.language or spec.language,
                    )
                )

            for asset in built:
                project.narration_assets.append(asset)
            project.status = CreationStatus.NARRATION
        except NARRATION_STAGE_ERRORS as exc:
            logger.warning("Narration generation failed for project %s: %s", project.id, exc)
            project.mark_failed(exc.code, exc.message)
        finally:
            self.session.commit()

        self.session.refresh(project)
        return project

    @staticmethod
    def _call_narration_provider(
        provider: NarrationProvider, request: NarrationRequest
    ) -> NarrationResult:
        """Call the provider and normalize its result (never leaks raw errors)."""
        try:
            result = provider.generate(request)
        except NarrationError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise NarrationGenerationFailedError(
                f"Narration provider raised an unexpected error: {exc}"
            ) from exc

        if not isinstance(result, NarrationResult):
            raise InvalidNarrationResultError(
                f"Narration provider returned {type(result).__name__}, "
                "expected a NarrationResult."
            )
        return result

    def _persist_narration_bytes(
        self,
        storage: StorageBackend | None,
        project_id: str,
        index: int,
        audio_format: str,
        audio_bytes: bytes | None,
    ) -> str | None:
        """
        Persist inline provider audio through the existing StorageBackend.

        Returns the storage-relative key, or None when the provider returned no
        bytes (an external reference instead, recorded on provider_asset_id).
        Audio is never written into the database, and no second filesystem
        abstraction is introduced.
        """
        if audio_bytes is None:
            return None
        if storage is None:
            raise NarrationStorageUnavailableError(
                "Narration provider returned inline audio but no StorageBackend "
                "was available to persist it."
            )
        return storage.save_stream(
            BytesIO(audio_bytes),
            subdir="narration",
            filename=f"{project_id}-{index:03d}.{audio_format}",
        )

    @staticmethod
    def _require_status(project: CreationProject, allowed: frozenset, stage: str) -> None:
        if project.status not in allowed:
            allowed_names = ", ".join(sorted(s.value for s in allowed))
            raise InvalidProjectStateError(
                f"Cannot run '{stage}' for project {project.id} in status "
                f"'{project.status.value}'. Allowed: {allowed_names}."
            )

    def _get_plan(self, project: CreationProject) -> ContentPlan:
        plan = (
            self.session.query(ContentPlan)
            .filter(ContentPlan.project_id == project.id)
            .one_or_none()
        )
        if plan is None:
            raise ProjectNotPlannedError(
                f"Project {project.id} has no content plan yet. Run 'plan' first."
            )
        return plan

    def _get_sections(self, project: CreationProject) -> list[ScriptSection]:
        sections = (
            self.session.query(ScriptSection)
            .filter(ScriptSection.project_id == project.id)
            .order_by(ScriptSection.sequence)
            .all()
        )
        if not sections:
            raise ProjectNotScriptedError(
                f"Project {project.id} has no script yet. Run 'script' first."
            )
        return sections

    def _get_scenes(self, project: CreationProject) -> list[Scene]:
        scenes = (
            self.session.query(Scene)
            .filter(Scene.project_id == project.id)
            .order_by(Scene.sequence)
            .all()
        )
        if not scenes:
            raise ProjectNotScenesError(
                f"Project {project.id} has no scenes yet. Run 'scenes' first."
            )
        return scenes

    @staticmethod
    def _resolve_age_target(value: str | None) -> AgeTarget:
        """
        Normalize and validate an age target.

        Falls back to settings.default_age_target when omitted/blank. Accepts
        any case/whitespace; unknown buckets raise UnknownAgeTargetError
        rather than silently defaulting.
        """
        candidate = (value or "").strip().lower() or settings.default_age_target.strip().lower()
        try:
            return AgeTarget(candidate)
        except ValueError as exc:
            allowed = ", ".join(sorted(t.value for t in AgeTarget))
            raise UnknownAgeTargetError(
                f"Unknown age target {value!r}. Allowed values: {allowed}."
            ) from exc
