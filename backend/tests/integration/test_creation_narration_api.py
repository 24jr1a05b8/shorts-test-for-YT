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
from app.pipeline.narration.errors import (
    NarrationGenerationFailedError,
    NarrationProviderConfigurationError,
)
from app.pipeline.narration.provider import NarrationProvider, NarrationResult
from app.storage.base import LocalStorageBackend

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


class _FakeLLMProvider(LLMProvider):
    def __init__(self):
        pass

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        if "content planner" in system_prompt:
            text = PLAN_JSON
        else:
            text = SCRIPT_JSON
        return LLMResponse(text=text, model="fake-model", provider="fake")


class _FakeNarrationProvider(NarrationProvider):
    """A5 provider double — no network, no API key, no real TTS."""

    def __init__(self, error=None, result=None):
        self._error = error
        self._result = result
        self.captured: list = []

    def generate(self, request):
        self.captured.append(request)
        if self._error is not None:
            raise self._error
        return self._result or NarrationResult(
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
    app.dependency_overrides[deps.get_narration_provider] = lambda: _FakeNarrationProvider()
    app.dependency_overrides[deps.get_storage] = lambda: LocalStorageBackend(root=tmp_path / "storage")

    with TestClient(app) as c:
        c.session_factory = TestSession
        yield c

    app.dependency_overrides.clear()


def _scripted_project(client) -> str:
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    assert client.post(f"/api/creation/projects/{pid}/plan").status_code == 200
    assert client.post(f"/api/creation/projects/{pid}/script").status_code == 200
    return pid


def test_post_narration_success_returns_detail_with_assets(client):
    pid = _scripted_project(client)

    resp = client.post(f"/api/creation/projects/{pid}/narration")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "narration"
    assert [n["sequence"] for n in body["narration_assets"]] == [0, 1]
    assert [n["script_section_id"] for n in body["narration_assets"]] == [
        s["id"] for s in body["sections"]
    ]
    assert body["narration_assets"][0]["status"] == "ready"
    assert body["narration_assets"][0]["provider"] == "fake"
    assert body["narration_assets"][0]["audio_format"] == "wav"
    assert body["narration_assets"][0]["sample_rate"] == 48000
    assert body["narration_assets"][0]["language"] == "en"
    # Parallel to A4: A5 never required visual assets.
    assert body["visual_assets"] == []


def test_get_narration_returns_list_in_order(client):
    pid = _scripted_project(client)
    assert client.post(f"/api/creation/projects/{pid}/narration").status_code == 200

    resp = client.get(f"/api/creation/projects/{pid}/narration")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [n["sequence"] for n in body] == [0, 1]
    assert [n["provider_asset_id"] for n in body] == ["audio-0", "audio-1"]


def test_get_narration_before_generation_returns_empty_list(client):
    pid = _scripted_project(client)

    resp = client.get(f"/api/creation/projects/{pid}/narration")

    assert resp.status_code == 200
    assert resp.json() == []


def test_post_narration_missing_project_returns_404(client):
    resp = client.post("/api/creation/projects/does-not-exist/narration")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_get_narration_missing_project_returns_404(client):
    resp = client.get("/api/creation/projects/does-not-exist/narration")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_post_narration_without_script_returns_409(client):
    created = client.post("/api/creation/projects", json={"topic": TOPIC})
    assert created.status_code == 201, created.text

    resp = client.post(f"/api/creation/projects/{created.json()['id']}/narration")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "project_not_scripted"


def test_post_narration_invalid_state_returns_409(client):
    pid = _scripted_project(client)
    session = client.session_factory()
    try:
        project = session.get(CreationProject, pid)
        project.status = CreationStatus.READY
        session.commit()
    finally:
        session.close()

    resp = client.post(f"/api/creation/projects/{pid}/narration")

    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "invalid_project_state"


def test_post_narration_provider_not_configured_returns_503(client):
    def raise_not_configured():
        raise NarrationProviderConfigurationError("no narration provider configured")

    # Script first — the A2 stages need the LLM provider.
    pid = _scripted_project(client)
    app.dependency_overrides[deps.get_narration_provider] = raise_not_configured

    resp = client.post(f"/api/creation/projects/{pid}/narration")

    assert resp.status_code == 503
    assert resp.json()["error_code"] == "narration_provider_not_configured"


def test_post_narration_provider_failure_marks_project_failed(client):
    pid = _scripted_project(client)
    app.dependency_overrides[deps.get_narration_provider] = lambda: _FakeNarrationProvider(
        error=NarrationGenerationFailedError("tts down")
    )

    resp = client.post(f"/api/creation/projects/{pid}/narration")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error_code"] == "narration_generation_failed"
    assert body["narration_assets"] == []


def test_post_narration_uses_injected_provider(client):
    pid = _scripted_project(client)
    provider = _FakeNarrationProvider()
    app.dependency_overrides[deps.get_narration_provider] = lambda: provider

    resp = client.post(f"/api/creation/projects/{pid}/narration")

    assert resp.status_code == 200, resp.text
    # Dependency injection: our fake was the one called, once per section.
    assert [r.sequence for r in provider.captured] == [0, 1]
    assert provider.captured[0].age_target == "preschool"