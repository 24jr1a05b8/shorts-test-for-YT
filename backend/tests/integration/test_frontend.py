from fastapi.testclient import TestClient

from app.main import app


def test_frontend_is_served_by_fastapi():
    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert 'id="page-content"' in response.text


def test_frontend_assets_are_served_by_fastapi():
    with TestClient(app) as client:
        response = client.get("/styles.css")

    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
