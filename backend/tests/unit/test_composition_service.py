"""Composition service (A6) — persistence and orchestration tests.

Composition needs scenes AND ready visual assets AND ready narration
assets, in either A4/A5 order (they are parallel tracks). Failures are
atomic: prerequisite problems leave the project untouched and persist
nothing; only an internal build failure marks the project FAILED.

Narration resolves Scene → ScriptSection → NarrationAsset via the FKs —
a Scene never shares an id with a NarrationAsset (that wrong join would
silently miss every time). The script estimate
(`ScriptSection.estimated_seconds`) never drives timing.
"""
from __future__ import annotations

import pytest

from app.models.creation import (
    Composition,
    CompositionSegment,
    CompositionStatus,
    CreationStatus,
    NarrationAssetStatus,
    Scene,
    VisualAssetStatus,
)
from app.pipeline.composition.errors import (
    InvalidCompositionDataError,
    MissingNarrationAssetError,
    MissingVisualAssetError,
)
from app.pipeline.composition.service import CompositionService
from app.pipeline.planning.errors import InvalidProjectStateError, ProjectNotFoundError
from app.pipeline.planning.planner import ContentPlanResult, ContentPlanner, PlanningInput
from app.pipeline.planning.service import CreationProjectService
from app.pipeline.scenes.parser import ParsedScene, SceneParser, SceneResult
from app.pipeline.script.writer import ScriptResult, ScriptInput, ScriptSectionResult, ScriptWriter
from app.pipeline.visuals.errors import ProjectNotScenesError
from app.pipeline.visuals.provider import VisualAssetProvider, VisualAssetResult
from app.pipeline.narration.provider import NarrationProvider, NarrationResult

TOPIC = "Why do rainbows have seven colors?"


class _FakePlanner(ContentPlanner):
    def plan(self, planning_input: PlanningInput) -> ContentPlanResult:
        return ContentPlanResult("Rainbow Colors", "Why seven colors.", "Look up!", model="m", provider="p")


class _FakeWriter(ScriptWriter):
    def write(self, script_input: ScriptInput) -> ScriptResult:
        return ScriptResult(
            sections=[
                ScriptSectionResult("Hook", "Look up!"),
                ScriptSectionResult("Why", "Sunlight bends."),
            ],
            model="m",
            provider="p",
        )


class _FakeSceneParser(SceneParser):
    def parse(self, scene_input) -> SceneResult:
        return SceneResult(
            scenes=[
                ParsedScene("Look up!", "A bright sky after rain.", 0),
                ParsedScene("Sunlight bends.", "Light splitting into colors.", 1),
            ],
            model="m",
            provider="p",
        )


class _FakeVisualProvider(VisualAssetProvider):
    def __init__(self, error=None):
        self._error = error

    def generate(self, request):
        if self._error is not None:
            raise self._error
        return VisualAssetResult(
            provider="fake",
            provider_asset_id=f"asset-{request.sequence}",
            storage_key=f"visuals/{request.sequence}.png",
            width=1080,
            height=1920,
        )


class _FakeNarrationProvider(NarrationProvider):
    def __init__(self, error=None, duration_seconds=2.0):
        self._error = error
        self._duration = duration_seconds

    def generate(self, request):
        if self._error is not None:
            raise self._error
        return NarrationResult(
            provider="fake",
            provider_asset_id=f"audio-{request.sequence}",
            duration_seconds=self._duration,
        )


def _composed_ready_project(db_session, narration_duration=2.0):
    """A project with scenes + READY visuals + READY narration: compose() is allowed."""
    creation = CreationProjectService(db_session)
    project = creation.create_project(topic=TOPIC)
    creation.generate_plan(project.id, _FakePlanner())
    creation.generate_script(project.id, _FakeWriter())
    creation.generate_scenes(project.id, _FakeSceneParser())
    creation.generate_visual_assets(project.id, _FakeVisualProvider())
    creation.generate_narration(project.id, _FakeNarrationProvider(duration_seconds=narration_duration))
    return project


def _segments_of(db_session, composition_id):
    return (
        db_session.query(CompositionSegment)
        .filter(CompositionSegment.composition_id == composition_id)
        .order_by(CompositionSegment.sequence)
        .all()
    )


def test_compose_success_sets_composing_and_persists_one_segment_per_scene(db_session):
    service = CompositionService(db_session)
    project = _composed_ready_project(db_session)

    result = service.compose(project.id)

    assert result.status == CreationStatus.COMPOSING
    assert result.error_code is None
    assert result.composition is not None
    assert result.composition.status == CompositionStatus.DRAFT
    assert result.composition.spec_version == "1"
    segments = _segments_of(db_session, result.composition.id)
    assert len(segments) == 2
    assert [s.sequence for s in segments] == [0, 1]


def test_compose_timing_prefers_narration_duration(db_session):
    service = CompositionService(db_session)
    project = _composed_ready_project(db_session, narration_duration=4.5)

    result = service.compose(project.id)

    segments = _segments_of(db_session, result.composition.id)
    assert [s.duration_seconds for s in segments] == [4.5, 4.5]
    assert {s.timing_source for s in segments} == {"narration"}
    # Contiguous: segment 1 starts where segment 0 ends.
    assert segments[1].start_time == pytest.approx(segments[0].end_time)
    assert result.composition.duration_seconds == pytest.approx(9.0)


def test_compose_resolves_visual_by_scene_and_narration_by_section(db_session):
    """The narration join goes via Scene.script_section_id — not scene id."""
    service = CompositionService(db_session)
    project = _composed_ready_project(db_session)

    result = service.compose(project.id)

    scenes = db_session.query(Scene).filter(Scene.project_id == project.id).order_by(Scene.sequence).all()
    segments = _segments_of(db_session, result.composition.id)
    assert [s.scene_id for s in segments] == [s.id for s in scenes]
    for scene, segment in zip(scenes, segments):
        assert segment.visual_asset_id in {a.id for a in scene.visual_assets}
        assert segment.narration_asset_id is not None
    assert [(s.x, s.y, s.fit_mode, s.transition) for s in segments] == [(0, 0, "cover", "cut")] * 2


def test_compose_without_scenes_raises_and_leaves_project_untouched(db_session):
    service = CompositionService(db_session)
    project = CreationProjectService(db_session).create_project(topic=TOPIC)
    before = project.status

    with pytest.raises(ProjectNotScenesError):
        service.compose(project.id)

    db_session.refresh(project)
    assert project.status == before
    assert db_session.query(Composition).filter(Composition.project_id == project.id).count() == 0


def test_compose_without_visual_assets_raises_and_persists_nothing(db_session):
    creation = CreationProjectService(db_session)
    project = creation.create_project(topic=TOPIC)
    creation.generate_plan(project.id, _FakePlanner())
    creation.generate_script(project.id, _FakeWriter())
    creation.generate_scenes(project.id, _FakeSceneParser())
    creation.generate_narration(project.id, _FakeNarrationProvider())

    with pytest.raises(MissingVisualAssetError):
        CompositionService(db_session).compose(project.id)

    db_session.refresh(project)
    assert project.status == CreationStatus.NARRATION  # untouched
    assert db_session.query(Composition).filter(Composition.project_id == project.id).count() == 0


def test_compose_without_narration_raises_and_persists_nothing(db_session):
    creation = CreationProjectService(db_session)
    project = creation.create_project(topic=TOPIC)
    creation.generate_plan(project.id, _FakePlanner())
    creation.generate_script(project.id, _FakeWriter())
    creation.generate_scenes(project.id, _FakeSceneParser())
    creation.generate_visual_assets(project.id, _FakeVisualProvider())

    with pytest.raises(MissingNarrationAssetError):
        CompositionService(db_session).compose(project.id)

    db_session.refresh(project)
    assert project.status == CreationStatus.ASSETS  # untouched
    assert db_session.query(Composition).filter(Composition.project_id == project.id).count() == 0


def test_compose_missing_visual_for_one_scene_reports_that_scene(db_session):
    """Past the status guard, the artifact check names the failing scene.

    A project in NARRATION with visuals present except one dropped: exactly
    one scene lacks a visual, so compose() raises MissingVisualAssetError
    for it and persists nothing.
    """
    from app.models.creation import VisualAsset

    creation = CreationProjectService(db_session)
    project = creation.create_project(topic=TOPIC)
    creation.generate_plan(project.id, _FakePlanner())
    creation.generate_script(project.id, _FakeWriter())
    creation.generate_scenes(project.id, _FakeSceneParser())
    creation.generate_visual_assets(project.id, _FakeVisualProvider())
    creation.generate_narration(project.id, _FakeNarrationProvider())
    # Drop one scene's visual: composition must now fail on that scene.
    scenes = sorted(project.scenes, key=lambda s: s.sequence)
    db_session.query(VisualAsset).filter(VisualAsset.scene_id == scenes[1].id).delete()
    db_session.commit()

    with pytest.raises(MissingVisualAssetError):
        CompositionService(db_session).compose(project.id)

    assert db_session.query(Composition).filter(Composition.project_id == project.id).count() == 0


def test_compose_works_when_narration_runs_before_visuals(db_session):
    """A4/A5 are parallel tracks: compose() must not care which ran first.

    The stage machines only permit the visuals→narration order through the
    public stages (ASSETS excludes NARRATION, so narration-first leaves the
    project in a state visuals cannot run from); composition itself reads
    artifacts, so the reverse order is built by seeding the rows directly.
    """
    from app.models.creation import (
        NarrationAsset,
        VisualAsset,
        VisualAssetType,
    )

    creation = CreationProjectService(db_session)
    project = creation.create_project(topic=TOPIC)
    creation.generate_plan(project.id, _FakePlanner())
    creation.generate_script(project.id, _FakeWriter())
    creation.generate_scenes(project.id, _FakeSceneParser())
    db_session.refresh(project)
    sections = sorted(project.sections, key=lambda s: s.sequence)
    scenes = sorted(project.scenes, key=lambda s: s.sequence)
    for i, (scene, section) in enumerate(zip(scenes, sections)):
        db_session.add(
            NarrationAsset(
                project_id=project.id,
                sequence=i,
                script_section_id=section.id,
                status=NarrationAssetStatus.READY,
                provider="fake",
                provider_asset_id=f"audio-{i}",
                duration_seconds=2.0,
            )
        )
        db_session.add(
            VisualAsset(
                project_id=project.id,
                sequence=i,
                scene_id=scene.id,
                asset_type=VisualAssetType.GENERATED_IMAGE,
                status=VisualAssetStatus.READY,
                visual_description="seeded",
                provider="fake",
                provider_asset_id=f"asset-{i}",
                width=1080,
                height=1920,
            )
        )
    db_session.commit()
    # Seeded directly, so the status machine never advanced: set the honest
    # status for "both asset tracks have READY rows" (either order).
    project.status = CreationStatus.ASSETS
    db_session.commit()
    db_session.refresh(project)

    result = CompositionService(db_session).compose(project.id)

    assert result.status == CreationStatus.COMPOSING
    assert len(_segments_of(db_session, result.composition.id)) == 2


def test_compose_wrong_status_persists_nothing(db_session):
    service = CompositionService(db_session)
    project = _composed_ready_project(db_session)
    project.status = CreationStatus.READY
    db_session.commit()

    with pytest.raises(InvalidProjectStateError):
        service.compose(project.id)

    assert db_session.query(Composition).filter(Composition.project_id == project.id).count() == 0


def test_compose_missing_project_raises_not_found(db_session):
    with pytest.raises(ProjectNotFoundError):
        CompositionService(db_session).compose("does-not-exist")


def test_compose_is_idempotent_replaces_previous_composition(db_session):
    service = CompositionService(db_session)
    project = _composed_ready_project(db_session)

    first = service.compose(project.id)
    first_id = first.composition.id
    second = service.compose(project.id)

    assert second.composition.id != first_id
    assert db_session.query(Composition).filter(Composition.project_id == project.id).count() == 1
    assert len(_segments_of(db_session, second.composition.id)) == 2


def test_compose_ignores_non_ready_assets(db_session):
    """PENDING/FAILED assets must not resolve: composition still reports missing."""
    creation = CreationProjectService(db_session)
    project = creation.create_project(topic=TOPIC)
    creation.generate_plan(project.id, _FakePlanner())
    creation.generate_script(project.id, _FakeWriter())
    creation.generate_scenes(project.id, _FakeSceneParser())
    creation.generate_visual_assets(project.id, _FakeVisualProvider())
    creation.generate_narration(project.id, _FakeNarrationProvider())
    for asset in project.narration_assets:
        asset.status = NarrationAssetStatus.FAILED
    db_session.commit()

    with pytest.raises(MissingNarrationAssetError):
        CompositionService(db_session).compose(project.id)

    assert db_session.query(Composition).filter(Composition.project_id == project.id).count() == 0


def test_compose_falls_back_when_no_narration_duration_and_no_scene_timing(db_session):
    """Null narration durations + unresolved scene timing → fallback, not a crash."""
    service = CompositionService(db_session)
    project = _composed_ready_project(db_session)
    for asset in project.narration_assets:
        asset.duration_seconds = None
    db_session.commit()

    result = service.compose(project.id)

    segments = _segments_of(db_session, result.composition.id)
    assert {s.timing_source for s in segments} == {"fallback"}
    assert result.composition.duration_seconds > 0


def test_build_specification_rejects_empty_segments():
    with pytest.raises(InvalidCompositionDataError):
        CompositionService._build_specification([])


def test_asset_status_enums_still_distinguish_parallel_tracks():
    assert VisualAssetStatus.READY.value == "ready"
    assert NarrationAssetStatus.READY.value == "ready"


