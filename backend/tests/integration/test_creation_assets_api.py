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
from app.pipeline.visuals.errors import (
    VisualGenerationFailedError,
    VisualProviderConfigurationError,
)
from app.pipeline.visuals.provider import VisualAssetProvider, VisualAssetResult

TOPIC = "Why do rainbows have seven colors?"

PLAN_JSON = json.dumps(
    {"title": "Rainbow Colors", "learning_objective": "Why seven colors.", "hook": "Look up!"}
)
SCRIPT_JSON = json.dumps({"sections": [{"heading": "Hook", "narration": "Look up!"}]})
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
            },
        ]
    }
)


class _FakeLLMProvider(LLMProvider):
    """Dispatches on the system prompt so one fake serves the A2/A3 stages."""

    def __init__(self, error=None):
        self._error = error

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        if self._error is not None:
            raise self._error
        if "content planner" in system_prompt:
            text = PLAN_JSON
        elif "storyboard artist" in system_prompt:
            text = SCENES_JSON
        else:
            text = SCRIPT_JSON
        return LLMResponse(text=text, model="fake-model", provider="fake")


class _FakeVisualProvider(VisualAssetProvider):
    """A4 provider double — no network, no API key, no real generation."""

    def __init__(self, error=None):
        self._error = error
        self.captured: list = []

    def generate(self, request):
        self.captured.append(request)
        if self._error is not None:
            raise self._error
        return VisualAssetResult(
            provider="fake",
            provider_asset_id=f"asset-{request.sequence}",
            storage_key=f"visuals/{request.sequence}.png",
            width=1080,
            height=1920,
        )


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
    app.dependency_overrides[deps.get_visual_asset_provider] = lambda: _FakeVisualProvider()

    with TestClient(app) as c:
        c.session_factory = TestSession
        yield c

    app.dependency_overrides.clear()


def _scened_project(client) -> str:
    """Create a project and run the A2/A3 stages so A4 is allowed."""
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/script").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/scenes").status_code == 200
    return pid


def test_post_assets_success_returns_detail_with_assets(client):
    pid = _scened_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/assets")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "assets"
    assert [a["sequence"] for a in body["visual_assets"]] == [0, 1]
    assert [a["scene_id"] for a in body["visual_assets"]] == [
        s["id"] for s in body["scenes"]
    ]
    assert body["visual_assets"][0]["status"] == "ready"
    assert body["visual_assets"][0]["asset_type"] == "generated_image"
    assert body["visual_assets"][0]["provider"] == "fake"
    assert body["visual_assets"][0]["aspect_ratio"] == "9:16"
    assert "preschool" in body["visual_assets"][0]["visual_description"]
    # A4 does not touch scene timing (that's A6).
    assert all(s["start_time"] is None for s in body["scenes"])


def test_get_assets_returns_list_in_order(client):
    pid = _scened_project(client)
    assert client.post(f"/api/creation/projects/{pid}/assets").status_code == 200

    resp = client.get(f"/api/creation/projects/{pid}/assets")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [a["sequence"] for a in body] == [0, 1]
    assert [a["provider_asset_id"] for a in body] == ["asset-0", "asset-1"]


def test_get_assets_before_generation_returns_empty_list(client):
    pid = _scened_project(client)

    resp = client.get(f"/api/creation/projects/{pid}/assets")

    assert resp.status_code == 200
    assert resp.json() == []


def test_post_assets_missing_project_returns_404(client):
    resp = client.post("/api/creation/projects/does-not-exist/assets")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_get_assets_missing_project_returns_404(client):
    resp = client.get("/api/creation/projects/does-not-exist/assets")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_post_assets_without_scenes_returns_409(client):
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    assert created.status_code == 201, created.text

    resp = client.post(f"/api/creation/projects/{created.json()['id']}/assets")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "project_not_scenes"


def test_post_assets_invalid_state_returns_409(client):
    pid = _scened_project(client)
    session = client.session_factory()
    try:
        project = session.get(CreationProject, pid)
        project.status = CreationStatus.READY
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/creation/projects/{pid}/assets")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "invalid_project_state"


def test_post_assets_provider_not_configured_returns_503(client):
    def raise_not_configured():
        raise VisualProviderConfigurationError("no visual provider configured")

    # Script the project first — the A2/A3 stages need the LLM provider.
    pid = _scened_project(client)
    app.dependency_overrides[deps.get_visual_asset_provider] = raise_not_configured

    resp = client.post(f"/api/creation/projects/{pid}/assets")

    assert resp.status_code == 503
    assert resp.json()["error_code"] == "visual_provider_not_configured"


def test_post_assets_provider_failure_marks_project_failed(client):
    pid = _scened_project(client)
    app.dependency_overrides[deps.get_visual_asset_provider] = lambda: _FakeVisualProvider(
        error=VisualGenerationFailedError("provider down")
    )

    resp = client.post(f"/api/creation/projects/{pid}/assets")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error_code"] == "visual_generation_failed"
    assert body["visual_assets"] == []


def test_post_assets_uses_injected_provider(client):
    pid = _scened_project(client)
    provider = _FakeVisualProvider()
    app.dependency_overrides[deps.get_visual_asset_provider] = lambda: provider

    resp = client.post(f"/api/creation/projects/{pid}/assets")

    assert resp.status_code == 200, resp.text
    # Dependency injection: our fake was the one called, once per scene.
    assert [r.sequence for r in provider.captured] == [0, 1]
    assert provider.captured[0].age_target == "preschool"