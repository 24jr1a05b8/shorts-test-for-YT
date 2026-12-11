from __future__ import annotations

import pytest

from app.models.creation import (
    CreationStatus,
    Scene,
    VisualAsset,
    VisualAssetStatus,
    VisualAssetType,
)
from app.pipeline.planning.errors import InvalidProjectStateError, ProjectNotFoundError
from app.pipeline.planning.planner import ContentPlanResult, ContentPlanner, PlanningInput
from app.pipeline.planning.service import CreationProjectService
from app.pipeline.scenes.parser import ParsedScene, SceneParser, SceneResult
from app.pipeline.script.writer import ScriptResult, ScriptInput, ScriptSectionResult, ScriptWriter
from app.pipeline.visuals.errors import (
    ProjectNotScenesError,
    VisualGenerationFailedError,
    VisualProviderConfigurationError,
)
from app.pipeline.visuals.provider import VisualAssetProvider, VisualAssetResult

TOPIC = "Why do rainbows have seven colors?"


class _FakePlanner(ContentPlanner):
    def plan(self, planning_input: PlanningInput) -> ContentPlanResult:
        return ContentPlanResult("Rainbow Colors", "Why seven colors.", "Look up!", model="m", provider="p")


class _FakeWriter(ScriptWriter):
    def write(self, script_input: ScriptInput) -> ScriptResult:
        return ScriptResult(
            sections=[ScriptSectionResult("Hook", "Look up!")], model="m", provider="p"
        )


class _FakeSceneParser(SceneParser):
    def parse(self, scene_input):
        return SceneResult(
            scenes=[
                ParsedScene("Look up!", "A bright sky after rain.", 0),
                ParsedScene("Sunlight bends.", "Light splitting into colors.", None),
            ],
            model="m",
            provider="p",
        )


class _FakeVisualProvider(VisualAssetProvider):
    def __init__(self, error=None, result=None):
        self._error = error
        self._result = result
        self.captured: list = []

    def generate(self, request):
        self.captured.append(request)
        if self._error is not None:
            raise self._error
        return self._result or VisualAssetResult(
            provider="fake",
            provider_asset_id=f"asset-{request.sequence}",
            storage_key=f"visuals/{request.sequence}.png",
            width=1080,
            height=1920,
        )


def _scened_project(db_session, age_target: str | None = None):
    """A project that has run A1-A3 (plan + script + scenes), so A4 is allowed."""
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC, age_target=age_target)
    service.generate_plan(project.id, _FakePlanner())
    service.generate_script(project.id, _FakeWriter())
    service.generate_scenes(project.id, _FakeSceneParser())
    return project


def _assets_of(db_session, project_id):
    return (
        db_session.query(VisualAsset)
        .filter(VisualAsset.project_id == project_id)
        .order_by(VisualAsset.sequence)
        .all()
    )


def test_generate_assets_success_sets_assets_status_and_persists_one_per_scene(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)

    result = service.generate_visual_assets(project.id, _FakeVisualProvider())

    assert result.status == CreationStatus.ASSETS
    assert result.error_code is None
    assert len(_assets_of(db_session, project.id)) == 2


def test_generate_assets_associates_each_asset_with_its_scene(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)
    scenes = (
        db_session.query(Scene).filter(Scene.project_id == project.id).order_by(Scene.sequence).all()
    )

    service.generate_visual_assets(project.id, _FakeVisualProvider())

    assert [a.scene_id for a in _assets_of(db_session, project.id)] == [s.id for s in scenes]


def test_generate_assets_preserves_scene_order_deterministically(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)
    provider = _FakeVisualProvider()

    service.generate_visual_assets(project.id, provider)

    # Provider is called once per scene, in scene-sequence order.
    assert [r.sequence for r in provider.captured] == [0, 1]
    assert [r.narration_text for r in provider.captured] == ["Look up!", "Sunlight bends."]
    assert [a.sequence for a in _assets_of(db_session, project.id)] == [0, 1]


def test_generate_assets_persists_provider_metadata(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)

    service.generate_visual_assets(project.id, _FakeVisualProvider())

    asset = _assets_of(db_session, project.id)[0]
    assert asset.status == VisualAssetStatus.READY
    assert asset.asset_type == VisualAssetType.GENERATED_IMAGE
    assert asset.provider == "fake"
    assert asset.provider_asset_id == "asset-0"
    assert asset.storage_key == "visuals/0.png"
    assert (asset.width, asset.height) == (1080, 1920)
    assert asset.duration_seconds is None
    assert asset.aspect_ratio == "9:16"


def test_generate_assets_propagates_age_target_and_plan_to_provider(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session, age_target="late_elementary")
    provider = _FakeVisualProvider()

    service.generate_visual_assets(project.id, provider)

    request = provider.captured[0]
    assert request.age_target == "late_elementary"
    assert request.title == "Rainbow Colors"
    assert request.learning_objective == "Why seven colors."
    assert request.hook == "Look up!"
    assert request.aspect_ratio == "9:16"
    assert (request.width, request.height) == (1080, 1920)
    # The deterministic spec is handed to the provider.
    assert "late_elementary" in request.visual_description


def test_generate_assets_without_scenes_raises_project_not_scenes(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)

    with pytest.raises(ProjectNotScenesError) as exc_info:
        service.generate_visual_assets(project.id, _FakeVisualProvider())

    assert exc_info.value.code == "project_not_scenes"


def test_generate_assets_missing_project_raises_project_not_found(db_session):
    service = CreationProjectService(db_session)

    with pytest.raises(ProjectNotFoundError):
        service.generate_visual_assets("does-not-exist", _FakeVisualProvider())


def test_generate_assets_invalid_state_raises(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)
    project.status = CreationStatus.READY
    db_session.commit()

    with pytest.raises(InvalidProjectStateError):
        service.generate_visual_assets(project.id, _FakeVisualProvider())


def test_generate_assets_without_provider_raises_configuration_error(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)

    with pytest.raises(VisualProviderConfigurationError) as exc_info:
        service.generate_visual_assets(project.id, None)

    assert exc_info.value.code == "visual_provider_not_configured"
    # Not swallowed as a project failure — the project is untouched.
    assert service.get_project(project.id).status == CreationStatus.SCENES


def test_generate_assets_provider_failure_marks_failed_and_persists_nothing(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)

    result = service.generate_visual_assets(
        project.id, _FakeVisualProvider(error=VisualGenerationFailedError("provider down"))
    )

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "visual_generation_failed"
    assert db_session.query(VisualAsset).filter(VisualAsset.project_id == project.id).count() == 0


def test_generate_assets_partial_failure_persists_no_assets(db_session):
    """A failure on the second scene must not leave the first asset behind."""

    class _FailsOnSecondScene(VisualAssetProvider):
        def generate(self, request):
            if request.sequence == 1:
                raise VisualGenerationFailedError("second scene failed")
            return VisualAssetResult(provider="fake", provider_asset_id="asset-0")

    service = CreationProjectService(db_session)
    project = _scened_project(db_session)

    result = service.generate_visual_assets(project.id, _FailsOnSecondScene())

    assert result.status == CreationStatus.FAILED
    assert db_session.query(VisualAsset).filter(VisualAsset.project_id == project.id).count() == 0


def test_generate_assets_invalid_provider_result_marks_failed(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)
    provider = _FakeVisualProvider(result="not a VisualAssetResult")  # type: ignore[arg-type]

    result = service.generate_visual_assets(project.id, provider)

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "invalid_visual_asset_result"


def test_generate_assets_regenerating_replaces_existing_assets(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)
    service.generate_visual_assets(project.id, _FakeVisualProvider())
    assert db_session.query(VisualAsset).filter(VisualAsset.project_id == project.id).count() == 2

    result = service.generate_visual_assets(project.id, _FakeVisualProvider())

    assert result.status == CreationStatus.ASSETS
    assert db_session.query(VisualAsset).filter(VisualAsset.project_id == project.id).count() == 2


def test_visual_asset_retrieval_is_ordered(db_session):
    service = CreationProjectService(db_session)
    project = _scened_project(db_session)
    service.generate_visual_assets(project.id, _FakeVisualProvider())

    fetched = service.get_project(project.id)

    assert [a.sequence for a in fetched.visual_assets] == [0, 1]
    assert [a.provider_asset_id for a in fetched.visual_assets] == ["asset-0", "asset-1"]