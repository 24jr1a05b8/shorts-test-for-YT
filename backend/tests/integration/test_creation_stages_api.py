from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import deps
from app.db import Base, get_session
from app.main import app
from app.models.creation import CreationProject, CreationStatus
from app.pipeline.llm.errors import LLMConfigurationError
from app.pipeline.llm.provider import LLMProvider, LLMResponse

TOPIC = "Why do rainbows have seven colors?"

PLAN_JSON = json.dumps(
    {"title": "Rainbow Colors", "learning_objective": "Why seven colors.", "hook": "Look up!"}
)
SCRIPT_JSON = json.dumps(
    {
        "sections": [
            {"heading": "Hook", "narration": "Look up!", "estimated_seconds": 3},
            {"heading": "Why", "narration": "Sunlight bends.", "estimated_seconds": 5},
        ]
    }
)


class _FakeLLMProvider(LLMProvider):
    """Dispatches on the system prompt so one fake serves both stages."""

    def __init__(self, plan_text=PLAN_JSON, script_text=SCRIPT_JSON, error=None):
        self._plan_text = plan_text
        self._script_text = script_text
        self._error = error

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        if self._error is not None:
            raise self._error
        text = self._plan_text if "content planner" in system_prompt else self._script_text
        return LLMResponse(text=text, model="fake-model", provider="fake")


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[deps.get_llm_provider] = lambda: _FakeLLMProvider()

    with TestClient(app) as c:
        c.session_factory = TestSession
        yield c

    app.dependency_overrides.clear()


def _create_project(client, topic=TOPIC, age_target=None):
    body: dict = {"topic": topic}
    if age_target:
        body["age_target"] = age_target
    resp = client.post("/api/creation/projects", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_plan_success_returns_detail_with_plan(client):
    pid = _create_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/plan")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "planning"
    assert body["llm_provider"] == "fake"
    assert body["llm_model"] == "fake-model"
    assert body["plan"]["title"] == "Rainbow Colors"
    assert body["plan"]["learning_objective"] == "Why seven colors."
    assert body["plan"]["hook"] == "Look up!"
    assert body["sections"] == []


def test_script_without_plan_returns_409(client):
    pid = _create_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/script")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "project_not_planned"


def test_plan_then_script_success_returns_ordered_sections(client):
    pid = _create_project(client)
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200

    resp = client.post(f"/api/creation/projects/{pid}/script")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "scripting"
    assert [s["sequence"] for s in body["sections"]] == [0, 1]
    assert [s["heading"] for s in body["sections"]] == ["Hook", "Why"]
    assert body["plan"]["title"] == "Rainbow Colors"


def test_plan_missing_project_returns_404(client):
    resp = client.post("/api/creation/projects/does-not-exist/plan")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_script_missing_project_returns_404(client):
    resp = client.post("/api/creation/projects/does-not-exist/script")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_plan_invalid_state_returns_409(client):
    pid = _create_project(client)
    session = client.session_factory()
    try:
        project = session.get(CreationProject, pid)
        project.status = CreationStatus.READY
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/creation/projects/{pid}/plan")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "invalid_project_state"


def test_plan_llm_not_configured_returns_503(client):
    def raise_not_configured():
        raise LLMConfigurationError("no provider configured")

    app.dependency_overrides[deps.get_llm_provider] = raise_not_configured
    pid = _create_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/plan")

    assert resp.status_code == 503
    assert resp.json()["error_code"] == "llm_configuration_error"


def test_plan_malformed_output_marks_project_failed(client):
    app.dependency_overrides[deps.get_llm_provider] = lambda: _FakeLLMProvider(plan_text="not json")
    pid = _create_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/plan")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error_code"] == "invalid_plan_output"


def test_script_malformed_output_marks_project_failed(client):
    pid = _create_project(client)
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200
    app.dependency_overrides[deps.get_llm_provider] = lambda: _FakeLLMProvider(script_text="not json")

    resp = client.post(f"/api/creation/projects/{pid}/script")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error_code"] == "invalid_script_output"

