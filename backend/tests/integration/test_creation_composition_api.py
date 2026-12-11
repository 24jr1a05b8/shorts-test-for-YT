"""A6 composition API — POST /compose + GET /composition.

Covers the endpoint contract only (domain logic is tested in
test_composition_service.py): success shape, 404s, 409 prerequisite /
state failures, and the empty-composition GET. Composition needs the
full chain — plan → script → scenes → visual assets → narration — built
with injected fakes, no network, no API key.
"""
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
from app.pipeline.llm.provider import LLMProvider, LLMResponse
from app.pipeline.narration.provider import NarrationProvider, NarrationResult
from app.pipeline.visuals.provider import VisualAssetProvider, VisualAssetResult

TOPIC = "Why do rainbows have seven colors?"

PLAN_JSON = json.dumps(
    {"title": "Rainbow Colors", "learning_objective": "Why seven colors.", "hook": "Look up!"}
)
SCRIPT_JSON = json.dumps(
    {
        "sections": [
            {"heading": "Hook", "narration": "Look up!"},
            {"heading": "Why", "narration": "Sunlight bends."},
        ]
    }
)
SCENES_JSON = json.dumps(
    {
        "scenes": [
            {
                "narration_text": "Look up!",
                "visual_brief": "A bright sky.",
                "script_section_sequence": 0,
            },
            {
                "narration_text": "Sunlight bends.",
                "visual_brief": "Light splitting.",
                "script_section_sequence": 1,
            },
        ]
    }
)


class _FakeLLMProvider(LLMProvider):
    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        if "content planner" in system_prompt:
            text = PLAN_JSON
        elif "storyboard artist" in system_prompt:
            text = SCENES_JSON
        else:
            text = SCRIPT_JSON
        return LLMResponse(text=text, model="fake-model", provider="fake")


class _FakeVisualProvider(VisualAssetProvider):
    def generate(self, request):
        return VisualAssetResult(
            provider="fake",
            provider_asset_id=f"asset-{request.sequence}",
            storage_key=f"visuals/{request.sequence}.png",
            width=1080,
            height=1920,
        )


class _FakeNarrationProvider(NarrationProvider):
    def generate(self, request):
        return NarrationResult(
            provider="fake",
            provider_asset_id=f"audio-{request.sequence}",
            duration_seconds=2.0,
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
    app.dependency_overrides[deps.get_narration_provider] = lambda: _FakeNarrationProvider()

    with TestClient(app) as c:
        c.session_factory = TestSession
        yield c

    app.dependency_overrides.clear()


def _ready_project(client) -> str:
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/script").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/scenes").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/assets").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/narration").status_code == 200
    return pid


def test_post_compose_success_returns_composing_with_draft(client):
    pid = _ready_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/compose")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "composing"
    assert body["composition"]["status"] == "draft"
    assert body["composition"]["aspect_ratio"] == "9:16"
    assert len(body["composition"]["segments"]) == 2
    assert [s["sequence"] for s in body["composition"]["segments"]] == [0, 1]
    assert body["composition"]["duration_seconds"] == pytest.approx(4.0)


def test_get_composition_after_compose(client):
    pid = _ready_project(client)
    assert client.post(f"/api/creation/projects/{pid}/compose").status_code == 200

    resp = client.get(f"/api/creation/projects/{pid}/composition")

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "draft"
    assert len(resp.json()["segments"]) == 2


def test_get_composition_before_compose_returns_404(client):
    pid = _ready_project(client)

    resp = client.get(f"/api/creation/projects/{pid}/composition")

    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "composition_not_found"


def test_post_compose_missing_project_returns_404(client):
    resp = client.post("/api/creation/projects/does-not-exist/compose")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_get_composition_missing_project_returns_404(client):
    resp = client.get("/api/creation/projects/does-not-exist/composition")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_post_compose_without_assets_returns_409(client):
    # A project with scenes but neither asset track: the status guard fires
    # before composition's artifact checks (a project that only has scenes
    # cannot be composed).
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    pid = created.json()["id"]
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/script").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/scenes").status_code == 200

    resp = client.post(f"/api/creation/projects/{pid}/compose")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "invalid_project_state"


def test_post_compose_without_narration_returns_409(client):
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    pid = created.json()["id"]
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/script").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/scenes").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/assets").status_code == 200

    resp = client.post(f"/api/creation/projects/{pid}/compose")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "composition_narration_missing"


def test_post_compose_invalid_state_returns_409(client):
    pid = _ready_project(client)
    session = client.session_factory()
    try:
        project = session.get(CreationProject, pid)
        project.status = CreationStatus.READY
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/creation/projects/{pid}/compose")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "invalid_project_state"

