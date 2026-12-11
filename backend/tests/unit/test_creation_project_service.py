from __future__ import annotations

import pytest

from app.core.config import settings
from app.models.creation import AgeTarget, CreationMode, CreationProject, CreationStatus
from app.pipeline.planning.errors import (
    InvalidTopicError,
    ProjectNotFoundError,
    UnknownAgeTargetError,
)
from app.pipeline.planning.service import CreationProjectService

TOPIC = "Why do rainbows have seven colors?"


def test_create_project_persists_and_initializes_to_draft(db_session):
    service = CreationProjectService(db_session)

    project = service.create_project(topic=TOPIC)

    assert project.id is not None and len(project.id) == 32
    assert project.topic == TOPIC
    assert project.age_target == settings.default_age_target
    assert project.status == CreationStatus.DRAFT
    assert project.mode == CreationMode.AUTONOMOUS
    # No generation stage has run, so no LLM metadata / error is recorded yet.
    assert project.llm_provider is None
    assert project.llm_model is None
    assert project.error_code is None
    assert project.error_message is None
    assert project.created_at is not None
    assert project.updated_at is not None

    # Actually persisted, not just held in the session.
    stored = db_session.get(CreationProject, project.id)
    assert stored is not None
    assert stored.topic == TOPIC
    assert stored.status == CreationStatus.DRAFT


def test_create_project_uses_explicit_age_target(db_session):
    service = CreationProjectService(db_session)

    project = service.create_project(topic=TOPIC, age_target=AgeTarget.EARLY_ELEMENTARY.value)

    assert project.age_target == AgeTarget.EARLY_ELEMENTARY.value


def test_create_project_normalizes_age_target_case_and_whitespace(db_session):
    service = CreationProjectService(db_session)

    project = service.create_project(topic=TOPIC, age_target="  PRESCHOOL ")

    assert project.age_target == AgeTarget.PRESCHOOL.value


def test_create_project_trims_topic(db_session):
    service = CreationProjectService(db_session)

    project = service.create_project(topic=f"  {TOPIC}  ")

    assert project.topic == TOPIC


def test_create_project_blank_topic_raises(db_session):
    service = CreationProjectService(db_session)

    with pytest.raises(InvalidTopicError) as exc_info:
        service.create_project(topic="   ")

    assert exc_info.value.code == "invalid_topic"


def test_create_project_unknown_age_target_raises(db_session):
    service = CreationProjectService(db_session)

    with pytest.raises(UnknownAgeTargetError) as exc_info:
        service.create_project(topic=TOPIC, age_target="toddler")

    assert exc_info.value.code == "unknown_age_target"


def test_get_project_round_trip(db_session):
    service = CreationProjectService(db_session)
    created = service.create_project(topic=TOPIC)

    fetched = service.get_project(created.id)

    assert fetched.id == created.id
    assert fetched.topic == TOPIC
    assert fetched.status == CreationStatus.DRAFT


def test_get_project_missing_raises(db_session):
    service = CreationProjectService(db_session)

    with pytest.raises(ProjectNotFoundError) as exc_info:
        service.get_project("does-not-exist")

    assert exc_info.value.code == "project_not_found"


def test_list_projects_returns_created_projects(db_session):
    service = CreationProjectService(db_session)
    a = service.create_project(topic="Topic A")
    b = service.create_project(topic="Topic B")

    ids = {p.id for p in service.list_projects()}

    assert {a.id, b.id} <= ids
