from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import deps
from app.db import Base, get_session
from app.main import app
from app.pipeline.transcription.backend import (
    TranscriptionBackend,
    TranscriptionResult,
    TranscriptionSegmentResult,
)
from app.storage.base import LocalStorageBackend

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


class _FakeBackend(TranscriptionBackend):
    """Avoids loading a real whisper model over the API layer in tests."""

    def transcribe(self, audio_path: Path, language: str | None = None) -> TranscriptionResult:
        return TranscriptionResult(
            language=language or "en",
            duration_seconds=1.5,
            segments=[
                TranscriptionSegmentResult(start_time=0.0, end_time=1.5, text="api test segment", sequence=0)
            ],
            model_size="small",
            device="cpu",
            compute_type="int8",
            transcription_seconds=0.2,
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

    storage_root = tmp_path / "storage"
    test_storage = LocalStorageBackend(root=storage_root)

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[deps.get_storage] = lambda: test_storage
    app.dependency_overrides[deps.get_transcription_backend] = lambda: _FakeBackend()

    with TestClient(app) as c:
        yield c

    app.dependency_overrides.clear()


def _upload_video(client, filename="sample_valid.mp4"):
    video_path = FIXTURES_DIR / filename
    with open(video_path, "rb") as f:
        resp = client.post("/api/videos/upload", files={"file": (filename, f, "video/mp4")})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_transcribe_endpoint_returns_completed_transcript(client):
    video_id = _upload_video(client)

    resp = client.post(f"/api/videos/{video_id}/transcribe", json={})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "complete"
    assert body["video_asset_id"] == video_id
    assert body["language"] == "en"
    assert len(body["segments"]) == 1
    assert body["segments"][0]["text"] == "api test segment"


def test_transcribe_endpoint_with_language_override(client):
    video_id = _upload_video(client)

    resp = client.post(f"/api/videos/{video_id}/transcribe", json={"language": "fr"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["language"] == "fr"


def test_transcribe_endpoint_unknown_video_returns_404(client):
    resp = client.post("/api/videos/does-not-exist/transcribe", json={})

    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "video_asset_not_found"


def test_get_transcript_endpoint_after_transcribe(client):
    video_id = _upload_video(client)
    client.post(f"/api/videos/{video_id}/transcribe", json={})

    resp = client.get(f"/api/videos/{video_id}/transcript")

    assert resp.status_code == 200
    assert resp.json()["video_asset_id"] == video_id


def test_get_transcript_endpoint_before_transcribe_returns_404(client):
    video_id = _upload_video(client)

    resp = client.get(f"/api/videos/{video_id}/transcript")

    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "not_found"


def test_transcribe_endpoint_no_audio_video_returns_no_audio_status(client):
    video_id = _upload_video(client, filename="sample_no_audio.mp4")

    resp = client.post(f"/api/videos/{video_id}/transcribe", json={})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "no_audio"
    assert body["segments"] == []
