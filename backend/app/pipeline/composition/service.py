"""
Composition service (A6) — builds and persists a project's composition.

The single entry point the API layer and the dev CLI call (mirrors
CreationProjectService / IngestionService); the routers hold no logic.

A6 produces a composition *specification* (data describing canvas, timing,
placement, and asset references) — never a rendered file. A later stage
consumes this to actually render. A6 performs no FFmpeg/subprocess/media work
and adds no captions, music, safety scoring, or publishing.

Prerequisites are checked as real artifacts, not from a status field alone,
because A4 (visual) and A5 (narration) are parallel tracks: composition needs
scenes AND ready visual assets AND ready narration assets, whichever order
those were produced in. Those failures are raised as clean domain errors and
leave the project untouched. Only an internal composition-build failure marks
the project FAILED, and nothing (Composition or CompositionSegment) is
persisted unless every scene resolves — the same atomic discipline as A4/A5.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import get_logger
from app.models.creation import (
    Composition,
    CompositionSegment,
    CompositionStatus,
    CreationProject,
    CreationStatus,
    NarrationAsset,
    NarrationAssetStatus,
    Scene,
    VisualAsset,
    VisualAssetStatus,
)
from app.pipeline.composition.errors import (
    CompositionError,
    InvalidCompositionDataError,
    MissingNarrationAssetError,
    MissingVisualAssetError,
)
from app.pipeline.composition.spec import (
    SPEC_VERSION,
    CompositionSpecification,
    SegmentSpec,
    build_placement,
    resolve_segment_duration,
)
from app.pipeline.planning.errors import (
    CreationError,
    InvalidProjectStateError,
    ProjectNotFoundError,
)
from app.pipeline.visuals.errors import ProjectNotScenesError

logger = get_logger(__name__)

# A6 requires BOTH parallel asset tracks to have run, so the allowed statuses
# are the two alternative "assets exist" states plus A6's own state and FAILED.
# Deliberately excludes earlier stages (e.g. `scenes`): a project that only has
# scenes cannot be composed. Independent artifact checks below are the real
# guarantee — this is just the coarse guard.
COMPOSITION_ALLOWED_STATUSES = frozenset(
    {
        CreationStatus.ASSETS,
        CreationStatus.NARRATION,
        CreationStatus.COMPOSING,
        CreationStatus.FAILED,
    }
)


class CompositionService:
    def __init__(self, session: Session):
        self.session = session

    def compose(self, project_id: str) -> CreationProject:
        """
        Build and persist the composition for `project_id` (A6).

        Raises (project left untouched, mapped to 409 by the API):
            ProjectNotFoundError / ProjectNotScenesError /
            InvalidProjectStateError / MissingVisualAssetError /
            MissingNarrationAssetError
        """
        project = self._get_project(project_id)
        scenes = self._get_scenes(project)
        self._require_status(project, COMPOSITION_ALLOWED_STATUSES, "compose")

        # Resolve everything BEFORE mutating anything: any failure here is a
        # clean domain error and leaves no partial composition behind.
        segments = self._resolve_segments(project, scenes)
        specification, total_duration = self._build_specification(segments)

        try:
            project.status = CreationStatus.COMPOSING
            project.error_code = None
            project.error_message = None

            composition = Composition(
                project_id=project.id,
                status=CompositionStatus.DRAFT,
                aspect_ratio=specification.aspect_ratio,
                width=specification.width,
                height=specification.height,
                fps=specification.fps,
                duration_seconds=total_duration,
                spec_version=specification.spec_version,
                spec=specification.to_json(),
                background_audio_ref=None,  # A6 adds no music
            )
            for item in segments:
                composition.segments.append(CompositionSegment(**item))

            # Replacing (not accumulating) the project's composition. The
            # relationship's delete-orphan cascade removes the old
            # Composition + segments — but it only fires at flush, and the
            # new Composition may be flushed in the same unit: flushing first
            # here forces the orphan DELETE to hit the DB before the new
            # INSERT, so the open transaction never holds a stale row with a
            # nulled project FK (not-null violation on re-compose).
            project.composition = None
            self.session.flush()
            project.composition = composition
        except (CompositionError, ValueError) as exc:
            logger.warning("Composition build failed for project %s: %s", project.id, exc)
            code = exc.code if isinstance(exc, CreationError) else "invalid_composition_data"
            message = exc.message if isinstance(exc, CreationError) else str(exc)
            project.mark_failed(code, message)
        finally:
            self.session.commit()

        self.session.refresh(project)
        return project

    def get_composition(self, project_id: str) -> Composition | None:
        """Return the project's current composition, or None if not built yet."""
        return self._get_project(project_id).composition


    # --- loading ---------------------------------------------------------

    def _get_project(self, project_id: str) -> CreationProject:
        project = self.session.get(CreationProject, project_id)
        if project is None:
            raise ProjectNotFoundError(f"No creation project with id '{project_id}'.")
        return project

    @staticmethod
    def _get_scenes(project: CreationProject) -> list[Scene]:
        scenes = sorted(project.scenes, key=lambda s: s.sequence)
        if not scenes:
            raise ProjectNotScenesError(
                f"Project {project.id} has no scenes yet. Run 'scenes' first."
            )
        return scenes

    @staticmethod
    def _require_status(project: CreationProject, allowed: frozenset, stage: str) -> None:
        if project.status not in allowed:
            allowed_names = ", ".join(sorted(s.value for s in allowed))
            raise InvalidProjectStateError(
                f"Cannot run '{stage}' for project {project.id} in status "
                f"'{project.status.value}'. Allowed: {allowed_names}."
            )

    # --- resolution ------------------------------------------------------

    @staticmethod
    def _index_ready_visuals(project: CreationProject) -> dict[str, list[VisualAsset]]:
        """READY visual assets per scene id, each group in sequence order."""
        index: dict[str, list[VisualAsset]] = {}
        ready = [a for a in project.visual_assets if a.status == VisualAssetStatus.READY]
        for asset in sorted(ready, key=lambda a: a.sequence):
            if asset.scene_id:
                index.setdefault(asset.scene_id, []).append(asset)
        return index

    @staticmethod
    def _index_ready_narration(project: CreationProject) -> dict[str, list[NarrationAsset]]:
        """READY narration assets per script section id, in sequence order."""
        index: dict[str, list[NarrationAsset]] = {}
        ready = [a for a in project.narration_assets if a.status == NarrationAssetStatus.READY]
        for asset in sorted(ready, key=lambda a: a.sequence):
            if asset.script_section_id:
                index.setdefault(asset.script_section_id, []).append(asset)
        return index

    @staticmethod
    def _resolve_visual(
        scene: Scene, visual_by_scene: dict[str, list[VisualAsset]]
    ) -> VisualAsset:
        """Exactly this scene's visual — never another scene's, never created here."""
        candidates = visual_by_scene.get(scene.id) or []
        if not candidates:
            raise MissingVisualAssetError(
                f"Scene {scene.id} (sequence {scene.sequence}) has no ready visual "
                "asset. Run 'assets' first."
            )
        # Deterministic: lowest sequence wins if a scene has several.
        return candidates[0]

    @staticmethod
    def _resolve_narration(
        project: CreationProject,
        scene: Scene,
        narration_by_section: dict[str, list[NarrationAsset]],
    ) -> NarrationAsset:
        """Resolve Scene → ScriptSection → NarrationAsset via the FKs (ids never shared)."""
        if scene.script_section_id is None:
            raise MissingNarrationAssetError(
                f"Scene {scene.id} (sequence {scene.sequence}) is not linked to a script "
                "section, so it cannot resolve narration."
            )
        candidates = narration_by_section.get(scene.script_section_id) or []
        if not candidates:
            raise MissingNarrationAssetError(
                f"Scene {scene.id} (sequence {scene.sequence}) has no ready narration "
                f"asset for script section {scene.script_section_id}. Run 'narration' first."
            )
        return candidates[0]

    def _resolve_segments(self, project: CreationProject, scenes: list[Scene]) -> list[dict]:
        """Resolve one segment dict per scene, laid end-to-end (contiguous timing).

        Timing per scene prefers the resolved narration audio duration, then
        the scene's own resolved start/end, then the configured fallback —
        via `resolve_segment_duration`. The script estimate is deliberately
        never consulted (see pipeline/composition/spec.py). Raises a clean
        domain error (missing visual / missing narration) on the first scene
        that cannot resolve — before anything is persisted.
        """
        visual_by_scene = self._index_ready_visuals(project)
        narration_by_section = self._index_ready_narration(project)

        segments: list[dict] = []
        cursor = 0.0
        for scene in scenes:
            visual = self._resolve_visual(scene, visual_by_scene)
            narration = self._resolve_narration(project, scene, narration_by_section)
            timing = resolve_segment_duration(
                narration_duration_seconds=narration.duration_seconds,
                scene_start_time=scene.start_time,
                scene_end_time=scene.end_time,
                fallback_seconds=settings.composition_fallback_duration_seconds,
            )
            start_time = cursor
            end_time = cursor + timing.duration_seconds
            segments.append(
                {
                    "sequence": scene.sequence,
                    "scene_id": scene.id,
                    "start_time": start_time,
                    "end_time": end_time,
                    "duration_seconds": timing.duration_seconds,
                    "timing_source": timing.source,
                    "visual_asset_id": visual.id,
                    "narration_asset_id": narration.id,
                    "width": settings.visual_width,
                    "height": settings.visual_height,
                    "transition": (
                        settings.composition_default_transition if scene.sequence > 0 else "cut"
                    ),
                }
            )
            cursor = end_time
        return segments

    @staticmethod
    def _build_specification(segments: list[dict]) -> tuple[CompositionSpecification, float]:
        """Assemble the serializable specification from resolved segment data."""
        if not segments:
            raise InvalidCompositionDataError("A composition needs at least one segment.")

        total_duration = segments[-1]["end_time"]
        if total_duration <= 0:
            raise InvalidCompositionDataError(
                f"Composition duration must be positive, got {total_duration}."
            )

        specification = CompositionSpecification(
            spec_version=SPEC_VERSION,
            aspect_ratio=settings.visual_aspect_ratio,
            width=settings.visual_width,
            height=settings.visual_height,
            fps=settings.composition_fps,
            duration_seconds=total_duration,
            segments=[
                SegmentSpec(
                    sequence=item["sequence"],
                    scene_id=item["scene_id"],
                    start_time=item["start_time"],
                    end_time=item["end_time"],
                    duration_seconds=item["duration_seconds"],
                    timing_source=item["timing_source"],
                    visual_asset_id=item["visual_asset_id"],
                    narration_asset_id=item["narration_asset_id"],
                    placement=build_placement(item["width"], item["height"]),
                    transition=item["transition"],
                )
                for item in segments
            ],
        )
        return specification, total_duration

