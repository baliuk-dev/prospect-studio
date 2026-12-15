from fastapi.testclient import TestClient

from app.main import create_app
from tests.helpers import head_revision


def test_health_ok(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["migrations"] == "applied"
    assert body["revision"] == head_revision()
    assert "X-Process-Time-Ms" in response.headers


def test_health_reports_missing_migrations(env):
    with TestClient(create_app()) as test_client:
        response = test_client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == "ok"
    assert body["migrations"] == "not_applied"


def test_root_serves_the_dashboard_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "PROSPECT STUDIO" in response.text


def test_unknown_route_uses_unified_error_format(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "http_404"

