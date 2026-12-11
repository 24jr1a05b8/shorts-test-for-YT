from __future__ import annotations

import pytest

from app.models.creation import ContentPlan, CreationStatus, ScriptSection
from app.pipeline.planning.errors import (
    InvalidProjectStateError,
    PlanGenerationFailedError,
    ProjectNotFoundError,
)
from app.pipeline.planning.planner import ContentPlanResult, ContentPlanner, PlanningInput
from app.pipeline.planning.service import CreationProjectService
from app.pipeline.script.errors import ProjectNotPlannedError, ScriptGenerationFailedError
from app.pipeline.script.writer import (
    ScriptInput,
    ScriptResult,
    ScriptSectionResult,
    ScriptWriter,
)

TOPIC = "Why do rainbows have seven colors?"


class _FakePlanner(ContentPlanner):
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.captured: PlanningInput | None = None

    def plan(self, planning_input: PlanningInput) -> ContentPlanResult:
        self.captured = planning_input
        if self._error is not None:
            raise self._error
        return self._result


class _FakeWriter(ScriptWriter):
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.captured: ScriptInput | None = None

    def write(self, script_input: ScriptInput) -> ScriptResult:
        self.captured = script_input
        if self._error is not None:
            raise self._error
        return self._result


def _plan_result() -> ContentPlanResult:
    return ContentPlanResult(
        title="Rainbow Colors",
        learning_objective="Why seven colors.",
        hook="Look up!",
        model="m",
        provider="p",
    )


def _script_result() -> ScriptResult:
    return ScriptResult(
        sections=[
            ScriptSectionResult(heading="Hook", narration="Look up!"),
            ScriptSectionResult(heading="Why", narration="Sunlight bends.", estimated_seconds=5.0),
        ],
        model="m",
        provider="p",
    )


def test_generate_plan_success_persists_plan_and_sets_planning_status(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)

    result = service.generate_plan(project.id, _FakePlanner(result=_plan_result()))

    assert result.status == CreationStatus.PLANNING
    assert result.error_code is None
    assert result.llm_provider == "p"
    assert result.llm_model == "m"
    plan = db_session.query(ContentPlan).filter(ContentPlan.project_id == project.id).one()
    assert plan.title == "Rainbow Colors"
    assert plan.learning_objective == "Why seven colors."
    assert plan.hook == "Look up!"


def test_generate_plan_receives_project_topic_and_age_target(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC, age_target="early_elementary")
    planner = _FakePlanner(result=_plan_result())

    service.generate_plan(project.id, planner)

    assert planner.captured.topic == TOPIC
    assert planner.captured.age_target == "early_elementary"


def test_generate_plan_failure_marks_project_failed_and_persists_nothing(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)

    result = service.generate_plan(
        project.id, _FakePlanner(error=PlanGenerationFailedError("boom"))
    )

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "plan_generation_failed"
    assert db_session.query(ContentPlan).count() == 0


def test_generate_plan_missing_project_raises(db_session):
    service = CreationProjectService(db_session)
    with pytest.raises(ProjectNotFoundError):
        service.generate_plan("does-not-exist", _FakePlanner(result=_plan_result()))


def test_generate_plan_invalid_state_raises(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)
    project.status = CreationStatus.READY
    db_session.commit()

    with pytest.raises(InvalidProjectStateError):
        service.generate_plan(project.id, _FakePlanner(result=_plan_result()))


def test_generate_script_without_plan_raises_not_planned(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)

    with pytest.raises(ProjectNotPlannedError):
        service.generate_script(project.id, _FakeWriter(result=_script_result()))


def test_generate_script_success_persists_ordered_sections_and_sets_scripting(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)
    service.generate_plan(project.id, _FakePlanner(result=_plan_result()))
    writer = _FakeWriter(result=_script_result())

    result = service.generate_script(project.id, writer)

    assert result.status == CreationStatus.SCRIPTING
    sections = (
        db_session.query(ScriptSection)
        .filter(ScriptSection.project_id == project.id)
        .order_by(ScriptSection.sequence)
        .all()
    )
    assert [s.sequence for s in sections] == [0, 1]
    assert [s.heading for s in sections] == ["Hook", "Why"]
    assert sections[1].estimated_seconds == 5.0
    # The project's plan is passed to the writer as context.
    assert writer.captured.title == "Rainbow Colors"
    assert writer.captured.learning_objective == "Why seven colors."
    assert writer.captured.age_target == project.age_target


def test_generate_script_failure_marks_project_failed(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)
    service.generate_plan(project.id, _FakePlanner(result=_plan_result()))

    result = service.generate_script(
        project.id, _FakeWriter(error=ScriptGenerationFailedError("boom"))
    )

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "script_generation_failed"
    assert db_session.query(ScriptSection).count() == 0


def test_replanning_clears_existing_script(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)
    service.generate_plan(project.id, _FakePlanner(result=_plan_result()))
    service.generate_script(project.id, _FakeWriter(result=_script_result()))
    assert db_session.query(ScriptSection).count() == 2

    replanned = service.generate_plan(project.id, _FakePlanner(result=_plan_result()))

    assert replanned.status == CreationStatus.PLANNING
    assert db_session.query(ScriptSection).count() == 0
    assert db_session.query(ContentPlan).count() == 1


def test_retrieval_via_project_relationship_is_ordered(db_session):
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)
    service.generate_plan(project.id, _FakePlanner(result=_plan_result()))
    service.generate_script(project.id, _FakeWriter(result=_script_result()))

    fetched = service.get_project(project.id)

    assert fetched.plan.title == "Rainbow Colors"
    assert [s.heading for s in fetched.sections] == ["Hook", "Why"]

