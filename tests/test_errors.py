from fastapi.testclient import TestClient

from app.core.errors import ConflictError, NotFoundError
from app.main import create_app


def build_client(env) -> TestClient:
    app = create_app()

    @app.get("/_t/not-found")
    def raise_not_found():
        raise NotFoundError("Бізнес не знайдено", details={"id": 5})

    @app.get("/_t/conflict")
    def raise_conflict():
        raise ConflictError("Дублікат")

    @app.get("/_t/boom")
    def raise_unexpected():
        raise RuntimeError("secret internal detail")

    @app.get("/_t/number")
    def number(n: int):
        return {"n": n}

    return TestClient(app, raise_server_exceptions=False)


def test_app_error_format(env):
    with build_client(env) as client:
        response = client.get("/_t/not-found")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "Бізнес не знайдено"
    assert error["details"] == {"id": 5}


def test_conflict_status(env):
    with build_client(env) as client:
        response = client.get("/_t/conflict")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_unexpected_error_does_not_leak_details(env):
    with build_client(env) as client:
        response = client.get("/_t/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret internal detail" not in response.text


def test_validation_error_format(env):
    with build_client(env) as client:
        response = client.get("/_t/number", params={"n": "abc"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert isinstance(error["details"], list)

