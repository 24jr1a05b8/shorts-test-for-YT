from __future__ import annotations

import pytest

from app.core.config import settings
from app.models.creation import CreationStatus, Scene, SceneStatus, ScriptSection
from app.pipeline.planning.errors import InvalidProjectStateError, ProjectNotFoundError
from app.pipeline.planning.planner import ContentPlanResult, ContentPlanner, PlanningInput
from app.pipeline.planning.service import CreationProjectService
from app.pipeline.scenes.errors import ProjectNotScriptedError, SceneGenerationFailedError
from app.pipeline.scenes.parser import ParsedScene, SceneInput, SceneParser, SceneResult
from app.pipeline.script.writer import ScriptResult, ScriptInput, ScriptSectionResult, ScriptWriter

TOPIC = "Why do rainbows have seven colors?"


def _default_scenes() -> list[ParsedScene]:
    return [
        ParsedScene("Look up!", "A bright sky after rain.", 0),
        ParsedScene("Sunlight bends.", "Light splitting into colors.", 1),
    ]


class _FakePlanner(ContentPlanner):
    def plan(self, planning_input: PlanningInput) -> ContentPlanResult:
        return ContentPlanResult("Rainbow Colors", "Why seven colors.", "Look up!", model="m", provider="p")


class _FakeWriter(ScriptWriter):
    def write(self, script_input: ScriptInput) -> ScriptResult:
        return ScriptResult(
            sections=[
                ScriptSectionResult("Hook", "Look up!"),
                ScriptSectionResult("Why", "Sunlight bends.", 5.0),
            ],
            model="m",
            provider="p",
        )


class _FakeParser(SceneParser):
    def __init__(self, scenes=None, error=None):
        self._scenes = scenes
        self._error = error
        self.captured: SceneInput | None = None

    def parse(self, scene_input: SceneInput) -> SceneResult:
        self.captured = scene_input
        if self._error is not None:
            raise self._error
        scenes = _default_scenes() if self._scenes is None else self._scenes
        return SceneResult(scenes=scenes, model="m", provider="p")


def _scripted_project(db_session, age_target: str | None = None):
    """A project that has run A1 + A2 (plan + script), so A3 is allowed."""
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC, age_target=age_target)
    service.generate_plan(project.id, _FakePlanner())
    service.generate_script(project.id, _FakeWriter())
    return project


def test_generate_scenes_success_sets_scenes_status_and_persists_scenes(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    result = service.generate_scenes(project.id, _FakeParser())

    assert result.status == CreationStatus.SCENES
    assert result.error_code is None
    assert result.llm_provider == "p"
    assert result.llm_model == "m"
    scenes = (
        db_session.query(Scene)
        .filter(Scene.project_id == project.id)
        .order_by(Scene.sequence)
        .all()
    )
    assert len(scenes) == 2


def test_generate_scenes_maps_scenes_to_script_sections(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    section_ids = {
        s.sequence: s.id
        for s in db_session.query(ScriptSection).filter(ScriptSection.project_id == project.id).all()
    }

    service.generate_scenes(project.id, _FakeParser())

    scenes = (
        db_session.query(Scene)
        .filter(Scene.project_id == project.id)
        .order_by(Scene.sequence)
        .all()
    )
    assert scenes[0].script_section_id == section_ids[0]
    assert scenes[1].script_section_id == section_ids[1]


def test_generate_scenes_assigns_deterministic_sequence_and_preserves_order(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    service.generate_scenes(project.id, _FakeParser())

    scenes = (
        db_session.query(Scene)
        .filter(Scene.project_id == project.id)
        .order_by(Scene.sequence)
        .all()
    )
    assert [s.sequence for s in scenes] == [0, 1]
    assert [s.narration_text for s in scenes] == ["Look up!", "Sunlight bends."]


def test_generate_scenes_leaves_timing_unresolved_and_scenes_pending(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    service.generate_scenes(project.id, _FakeParser())

    for scene in db_session.query(Scene).filter(Scene.project_id == project.id).all():
        assert scene.start_time is None
        assert scene.end_time is None
        assert scene.status == SceneStatus.PENDING


def test_generate_scenes_passes_project_age_target_plan_and_sections(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session, age_target="early_elementary")
    parser = _FakeParser()

    service.generate_scenes(project.id, parser)

    captured = parser.captured
    assert captured.age_target == "early_elementary"
    assert captured.title == "Rainbow Colors"
    assert captured.learning_objective == "Why seven colors."
    assert captured.hook == "Look up!"
    assert [s.sequence for s in captured.script_sections] == [0, 1]
    assert captured.script_sections[0].heading == "Hook"
    assert captured.script_sections[1].narration == "Sunlight bends."


def test_generate_scenes_truncates_to_scene_max_count(db_session, monkeypatch):
    monkeypatch.setattr(settings, "scene_max_count", 1)
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    result = service.generate_scenes(project.id, _FakeParser())

    scenes = (
        db_session.query(Scene)
        .filter(Scene.project_id == project.id)
        .order_by(Scene.sequence)
        .all()
    )
    # Keeps the FIRST N deterministically.
    assert len(scenes) == 1
    assert scenes[0].narration_text == "Look up!"
    assert result.status == CreationStatus.SCENES


def test_generate_scenes_unlimited_when_scene_max_count_is_zero(db_session, monkeypatch):
    monkeypatch.setattr(settings, "scene_max_count", 0)
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    service.generate_scenes(project.id, _FakeParser())

    assert db_session.query(Scene).filter(Scene.project_id == project.id).count() == 2


def test_generate_scenes_duration_over_limit_is_advisory_only(db_session, monkeypatch):
    # Script sections estimate 3s + 5s = 8s, above a deliberately tiny limit.
    monkeypatch.setattr(settings, "scene_max_duration_seconds", 1.0)
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    result = service.generate_scenes(project.id, _FakeParser())

    # Advisory only: the stage still succeeds with both scenes.
    assert result.status == CreationStatus.SCENES
    assert db_session.query(Scene).filter(Scene.project_id == project.id).count() == 2


def test_generate_scenes_without_script_raises_project_not_scripted(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)

    with pytest.raises(ProjectNotScriptedError) as exc_info:
        service.generate_scenes(project.id, _FakeParser())

    assert exc_info.value.code == "project_not_scripted"


def test_generate_scenes_missing_project_raises_project_not_found(db_session):
    service = CreationProjectService(db_session)

    with pytest.raises(ProjectNotFoundError):
        service.generate_scenes("does-not-exist", _FakeParser())


def test_generate_scenes_invalid_state_raises(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    project.status = CreationStatus.READY
    db_session.commit()

    with pytest.raises(InvalidProjectStateError):
        service.generate_scenes(project.id, _FakeParser())


def test_generate_scenes_failure_marks_project_failed_and_persists_nothing(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    result = service.generate_scenes(
        project.id, _FakeParser(error=SceneGenerationFailedError("boom"))
    )

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "scene_generation_failed"
    assert db_session.query(Scene).filter(Scene.project_id == project.id).count() == 0


def test_generate_scenes_regenerating_replaces_existing_scenes(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    service.generate_scenes(project.id, _FakeParser())
    assert db_session.query(Scene).filter(Scene.project_id == project.id).count() == 2

    reparsed = service.generate_scenes(project.id, _FakeParser(scenes=[ParsedScene("Only one.", "One.", None)]))

    scenes = db_session.query(Scene).filter(Scene.project_id == project.id).all()
    assert reparsed.status == CreationStatus.SCENES
    assert len(scenes) == 1
    assert scenes[0].sequence == 0
    assert scenes[0].script_section_id is None


def test_scene_retrieval_via_project_relationship_is_ordered(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    service.generate_scenes(project.id, _FakeParser())

    fetched = service.get_project(project.id)

    assert [s.narration_text for s in fetched.scenes] == ["Look up!", "Sunlight bends."]
    assert [s.sequence for s in fetched.scenes] == [0, 1]

