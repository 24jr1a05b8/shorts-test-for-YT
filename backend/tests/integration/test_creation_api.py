from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db import Base, get_session
from app.main import app

TOPIC = "Why do rainbows have seven colors?"


@pytest.fixture()
def client(tmp_path):
    # Isolated DB per test, same pattern as the other integration test modules.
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

    with TestClient(app) as c:
        yield c

    app.dependency_overrides.clear()


def test_create_project_returns_201_with_defaults(client):
    resp = client.post("/api/creation/projects", json={"topic": TOPIC})

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["id"] and len(body["id"]) == 32
    assert body["topic"] == TOPIC
    assert body["age_target"] == settings.default_age_target
    assert body["status"] == "draft"
    assert body["mode"] == "autonomous"
    assert body["llm_provider"] is None
    assert body["llm_model"] is None
    assert body["error_code"] is None


def test_create_project_with_explicit_age_target(client):
    resp = client.post(
        "/api/creation/projects", json={"topic": TOPIC, "age_target": "early_elementary"}
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["age_target"] == "early_elementary"


def test_create_project_unknown_age_target_returns_422(client):
    resp = client.post(
        "/api/creation/projects", json={"topic": TOPIC, "age_target": "toddler"}
    )

    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "unknown_age_target"


def test_create_project_blank_topic_returns_422(client):
    resp = client.post("/api/creation/projects", json={"topic": "   "})

    assert resp.status_code == 422
    assert resp.json()["detail"]["error_code"] == "invalid_topic"


def test_create_project_missing_topic_returns_422(client):
    resp = client.post("/api/creation/projects", json={})

    assert resp.status_code == 422
    # Pydantic request-validation error shape (list of field errors).
    assert isinstance(resp.json()["detail"], list)


def test_get_project_after_create(client):
    created = client.post("/api/creation/projects", json={"topic": TOPIC}).json()

    resp = client.get(f"/api/creation/projects/{created['id']}")

    assert resp.status_code == 200
    assert resp.json()["id"] == created["id"]
    assert resp.json()["topic"] == TOPIC
    assert resp.json()["status"] == "draft"
    assert resp.json()["plan"] is None
    assert resp.json()["sections"] == []
    assert resp.json()["scenes"] == []


def test_get_missing_project_returns_404(client):
    resp = client.get("/api/creation/projects/does-not-exist")

    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "project_not_found"


def test_list_projects_includes_created(client):
    a = client.post("/api/creation/projects", json={"topic": "Topic A"}).json()
    b = client.post("/api/creation/projects", json={"topic": "Topic B"}).json()

    resp = client.get("/api/creation/projects")

    assert resp.status_code == 200
    ids = {p["id"] for p in resp.json()}
    assert {a["id"], b["id"]} <= ids
