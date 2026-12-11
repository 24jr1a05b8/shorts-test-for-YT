from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import deps
from app.db import Base, get_session
from app.main import app
from app.storage.base import LocalStorageBackend

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # Isolated DB per test.
    engine = create_engine(f"sqlite:///{tmp_path}/test.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    # Isolated storage per test.
    storage_root = tmp_path / "storage"
    test_storage = LocalStorageBackend(root=storage_root)

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[deps.get_storage] = lambda: test_storage

    with TestClient(app) as c:
        yield c

    app.dependency_overrides.clear()


def test_health_check(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_upload_valid_video(client):
    video_path = FIXTURES_DIR / "sample_valid.mp4"
    with open(video_path, "rb") as f:
        resp = client.post(
            "/api/videos/upload",
            files={"file": ("sample_valid.mp4", f, "video/mp4")},
        )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "ready"
    assert body["source_type"] == "upload"
    assert body["has_audio"] is True
    assert body["width"] == 320
    assert body["height"] == 240
    assert body["duration_seconds"] > 0
    assert "id" in body


def test_upload_unsupported_extension_returns_422(client):
    fake_file = FIXTURES_DIR / "sample_unsupported.txt"
    with open(fake_file, "rb") as f:
        resp = client.post(
            "/api/videos/upload",
            files={"file": ("notes.txt", f, "text/plain")},
        )

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "unsupported_format"


def test_upload_corrupt_video_returns_422(client):
    corrupt_file = FIXTURES_DIR / "sample_corrupt.mp4"
    with open(corrupt_file, "rb") as f:
        resp = client.post(
            "/api/videos/upload",
            files={"file": ("broken.mp4", f, "video/mp4")},
        )

    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["error_code"] == "corrupt_video"


def test_get_video_after_upload(client):
    video_path = FIXTURES_DIR / "sample_valid.mp4"
    with open(video_path, "rb") as f:
        upload_resp = client.post(
            "/api/videos/upload",
            files={"file": ("sample_valid.mp4", f, "video/mp4")},
        )
    video_id = upload_resp.json()["id"]

    get_resp = client.get(f"/api/videos/{video_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == video_id


def test_get_nonexistent_video_returns_404(client):
    resp = client.get("/api/videos/does-not-exist")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "not_found"


def test_youtube_without_rights_confirmation_returns_422(client):
    resp = client.post(
        "/api/videos/youtube",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "rights_confirmed": False},
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "rights_confirmation_required"


def test_youtube_invalid_url_returns_422(client):
    resp = client.post(
        "/api/videos/youtube",
        json={"url": "not-a-url", "rights_confirmed": True},
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "invalid_youtube_url"
