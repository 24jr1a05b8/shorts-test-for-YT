from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import deps
from app.db import Base, get_session
from app.main import app
from app.pipeline.llm.errors import LLMConfigurationError
from app.pipeline.llm.provider import LLMProvider, LLMResponse
from app.pipeline.transcription.backend import (
    TranscriptionBackend,
    TranscriptionResult,
    TranscriptionSegmentResult,
)
from app.storage.base import LocalStorageBackend

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


class _FakeTranscriptionBackend(TranscriptionBackend):
    def transcribe(self, audio_path: Path, language: str | None = None) -> TranscriptionResult:
        return TranscriptionResult(
            language=language or "en",
            duration_seconds=3.0,
            segments=[
                TranscriptionSegmentResult(start_time=0.0, end_time=3.0, text="A whole video in one line.", sequence=0)
            ],
            model_size="small",
            device="cpu",
            compute_type="int8",
            transcription_seconds=0.1,
        )


class _FakeLLMProvider(LLMProvider):
    def __init__(self, text='[{"start_time": 0.0, "end_time": 3.0, "title": "Hook", "transcript_excerpt": "x", "reason": "y", "confidence": 0.7}]'):
        self._text = text

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        return LLMResponse(text=self._text, model="fake-model", provider="fake")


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

    storage_root = tmp_path / "storage"
    test_storage = LocalStorageBackend(root=storage_root)

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[deps.get_storage] = lambda: test_storage
    app.dependency_overrides[deps.get_transcription_backend] = lambda: _FakeTranscriptionBackend()
    app.dependency_overrides[deps.get_llm_provider] = lambda: _FakeLLMProvider()

    with TestClient(app) as c:
        yield c

    app.dependency_overrides.clear()


def _upload_and_transcribe(client, filename="sample_valid.mp4"):
    video_path = FIXTURES_DIR / filename
    with open(video_path, "rb") as f:
        resp = client.post("/api/videos/upload", files={"file": (filename, f, "video/mp4")})
    assert resp.status_code == 201, resp.text
    video_id = resp.json()["id"]

    resp = client.post(f"/api/videos/{video_id}/transcribe", json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "complete"
    return video_id


def test_detect_candidates_endpoint_returns_completed_run(client):
    video_id = _upload_and_transcribe(client)

    resp = client.post(f"/api/videos/{video_id}/candidates")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "complete"
    assert body["video_asset_id"] == video_id
    assert body["llm_provider"] == "fake"
    assert len(body["candidates"]) == 1
    assert body["candidates"][0]["title"] == "Hook"
    # Excerpt was derived from the real transcript, not the LLM's placeholder "x".
    assert body["candidates"][0]["transcript_excerpt"] == "A whole video in one line."


def test_detect_candidates_endpoint_no_transcript_returns_404(client):
    video_path = FIXTURES_DIR / "sample_valid.mp4"
    with open(video_path, "rb") as f:
        resp = client.post("/api/videos/upload", files={"file": ("v.mp4", f, "video/mp4")})
    video_id = resp.json()["id"]

    resp = client.post(f"/api/videos/{video_id}/candidates")

    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "transcript_not_found"


def test_get_candidates_endpoint_after_detection(client):
    video_id = _upload_and_transcribe(client)
    client.post(f"/api/videos/{video_id}/candidates")

    resp = client.get(f"/api/videos/{video_id}/candidates")

    assert resp.status_code == 200
    assert resp.json()["video_asset_id"] == video_id


def test_get_candidates_endpoint_before_detection_returns_404(client):
    video_id = _upload_and_transcribe(client)

    resp = client.get(f"/api/videos/{video_id}/candidates")

    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "not_found"


def test_detect_candidates_endpoint_llm_not_configured_returns_503(client):
    def raise_not_configured():
        raise LLMConfigurationError("no provider configured")

    app.dependency_overrides[deps.get_llm_provider] = raise_not_configured
    video_id = _upload_and_transcribe(client)

    resp = client.post(f"/api/videos/{video_id}/candidates")

    assert resp.status_code == 503
    assert resp.json()["error_code"] == "llm_configuration_error"


def test_detect_candidates_endpoint_malformed_llm_output_returns_failed_run(client):
    app.dependency_overrides[deps.get_llm_provider] = lambda: _FakeLLMProvider(text="not json at all")
    video_id = _upload_and_transcribe(client)

    resp = client.post(f"/api/videos/{video_id}/candidates")

    # The service catches CandidateDetectionError internally and persists a
    # FAILED run rather than raising — same shape as Phase 2's transcribe
    # endpoint. The 200 status here mirrors that: the *request* succeeded,
    # the *detection* did not.
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error_code"] == "invalid_candidate_output"
