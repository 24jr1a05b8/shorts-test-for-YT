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
SCENES_JSON = json.dumps(
    {
        "scenes": [
            {
                "narration_text": "Look up!",
                "visual_brief": "A bright sky after rain.",
                "script_section_sequence": 0,
            },
            {
                "narration_text": "Sunlight bends.",
                "visual_brief": "Light splitting into colors.",
                "script_section_sequence": 1,
            },
        ]
    }
)


class _FakeLLMProvider(LLMProvider):
    """Dispatches on the system prompt so one fake serves all three stages."""

    def __init__(self, plan_text=PLAN_JSON, script_text=SCRIPT_JSON, scenes_text=SCENES_JSON, error=None):
        self._plan_text = plan_text
        self._script_text = script_text
        self._scenes_text = scenes_text
        self._error = error

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        if self._error is not None:
            raise self._error
        if "content planner" in system_prompt:
            text = self._plan_text
        elif "storyboard artist" in system_prompt:
            text = self._scenes_text
        else:
            text = self._script_text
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


def _scripted_project(client) -> str:
    """Create a project and run the A2 stages so A3 is allowed."""
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/script").status_code == 200
    return pid


def test_scenes_success_returns_detail_with_ordered_scenes(client):
    pid = _scripted_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/scenes")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "scenes"
    assert [s["sequence"] for s in body["scenes"]] == [0, 1]
    assert [s["narration_text"] for s in body["scenes"]] == ["Look up!", "Sunlight bends."]
    assert body["scenes"][0]["visual_brief"] == "A bright sky after rain."
    # Timing is unresolved until composition (A6); scenes start pending.
    assert all(s["start_time"] is None and s["end_time"] is None for s in body["scenes"])
    assert all(s["status"] == "pending" for s in body["scenes"])
    # Prior stages' artifacts are still present in the detail response.
    assert body["plan"]["title"] == "Rainbow Colors"
    assert len(body["sections"]) == 2
    # The injected provider was actually used (dependency injection).
    assert body["llm_provider"] == "fake"
    assert body["llm_model"] == "fake-model"


def test_scenes_missing_project_returns_404(client):
    resp = client.post("/api/creation/projects/does-not-exist/scenes")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_scenes_without_script_returns_409(client):
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    assert created.status_code == 201, created.text

    resp = client.post(f"/api/creation/projects/{created.json()['id']}/scenes")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "project_not_scripted"


def test_scenes_invalid_state_returns_409(client):
    pid = _scripted_project(client)
    session = client.session_factory()
    try:
        project = session.get(CreationProject, pid)
        project.status = CreationStatus.READY
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/creation/projects/{pid}/scenes")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "invalid_project_state"


def test_scenes_llm_not_configured_returns_503(client):
    def raise_not_configured():
        raise LLMConfigurationError("no provider configured")

    # Script the project with the working fake FIRST — /plan and /script also
    # need a provider — then break the provider for the /scenes call only.
    pid = _scripted_project(client)
    app.dependency_overrides[deps.get_llm_provider] = raise_not_configured

    resp = client.post(f"/api/creation/projects/{pid}/scenes")

    assert resp.status_code == 503
    assert resp.json()["error_code"] == "llm_configuration_error"


def test_scenes_malformed_output_marks_project_failed(client):
    pid = _scripted_project(client)
    app.dependency_overrides[deps.get_llm_provider] = lambda: _FakeLLMProvider(scenes_text="not json")

    resp = client.post(f"/api/creation/projects/{pid}/scenes")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error_code"] == "invalid_scene_output"
    assert body["scenes"] == []

