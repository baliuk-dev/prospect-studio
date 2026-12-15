"""Stage 11.7 security audit: local request guard (CSRF, DNS rebinding) and code checks."""
import re
from pathlib import Path

import pytest

from app.core import request_guard
from app.core.config import Settings, get_settings
from tests.demo_data import create_business, create_demo, detail, png, section, upload

ROOT = Path(__file__).resolve().parents[1]
GOALS = {"leads_target": 10, "contacts_target": 5, "demos_target": 2, "proposals_target": 1,
         "clients_target": 1, "revenue_target": 0}


def _goals(client, **headers):
    current = client.get("/api/analytics/goals").json()
    return client.put("/api/analytics/goals", json=current, headers=headers)


def test_same_origin_and_plain_clients_pass(client):
    assert _goals(client).status_code == 200  # tests, scripts, curl: no Origin
    assert _goals(client, origin="http://testserver").status_code == 200
    assert _goals(client, **{"sec-fetch-site": "same-origin"}).status_code == 200
    assert _goals(client, **{"sec-fetch-site": "none"}).status_code == 200


@pytest.mark.parametrize("headers", [
    {"origin": "https://evil.example"},
    {"origin": "http://testserver.evil.example"},
    {"origin": "http://127.0.0.1:8790"},  # another local port is another origin
    {"origin": "null"},
    {"sec-fetch-site": "cross-site"},
    {"sec-fetch-site": "same-site"},
])
def test_cross_site_changes_are_refused(client, headers):
    response = _goals(client, **headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "cross_origin"


def test_cross_site_reads_and_post_without_body(client):
    # Reading is not a change (the browser itself hides cross-origin responses).
    assert client.get("/api/health", headers={"origin": "https://evil.example"}).status_code == 200
    # A body-less "simple" form POST from another site never reaches the endpoint.
    response = client.post("/api/backups", headers={"origin": "https://evil.example",
                                                    "content-type": "text/plain"})
    assert response.status_code == 403


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "[::1]:8000",
                                  "192.168.1.20:8000", "app.localhost", "testserver"])
def test_local_hosts_pass(client, host):
    assert client.get("/api/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "127.0.0.1.nip.io:8000"])
def test_foreign_host_is_refused(client, host):
    response = client.get("/api/health", headers={"host": host})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "host_not_allowed"
    assert client.get("/", headers={"host": host}).status_code == 400


def test_configured_hosts(env, monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "crm.local, office-pc:8000")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://demo.example.com/")
    get_settings.cache_clear()
    extra = request_guard.allowed_hosts(get_settings())
    assert extra == {"crm.local", "office-pc", "demo.example.com"}
    for host in ("crm.local", "office-pc:8000", "demo.example.com"):
        assert request_guard.host_allowed(host, extra)
    assert not request_guard.host_allowed("evil.example", extra)
    # A proxy that rewrites Host to 127.0.0.1 still lets the app's own pages change data.
    assert request_guard.check("POST", {"host": "127.0.0.1:8000",
                                        "origin": "https://demo.example.com"}, extra) is None
    assert request_guard.check("POST", {"host": "127.0.0.1:8000",
                                        "origin": "https://evil.example"}, extra) is not None
    assert request_guard.host_allowed("anything.example", {"*"})
    assert request_guard.check("POST", {"host": "x", "origin": "https://evil.example"},
                               {"*"}) is not None  # "*" only turns off the Host check


def test_origin_normalisation():
    same = request_guard.same_origin
    assert same("http://localhost", "localhost:80", None)
    assert same("https://crm.example", "crm.example:443", None)
    assert same("http://LOCALHOST:8000", "localhost:8000", None)
    assert same("https://demo.trycloudflare.com", "127.0.0.1:8000", "demo.trycloudflare.com")
    assert not same("http://localhost:8001", "localhost:8000", None)
    assert not same("file://", "localhost:8000", None)
    assert Settings(allowed_hosts="").allowed_hosts == ""


def _python_sources():
    for folder in ("app", "scripts", "migrations"):
        yield from (ROOT / folder).rglob("*.py")


def test_no_dangerous_calls_in_code():
    pattern = re.compile(r"\b(eval|exec)\(|shell\s*=\s*True|\bpickle\b|\bos\.system\(|"
                         r"yaml\.load\(|\bmarshal\b|verify\s*=\s*False")
    found = [f"{path.relative_to(ROOT)}:{n}" for path in _python_sources()
             for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if pattern.search(line)]
    assert found == []


def test_templates_do_not_disable_escaping():
    found = []
    for path in (ROOT / "frontend" / "templates").rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"\|\s*safe\b|autoescape\s+false|Markup\(", text):
            found.append(path.name)
    assert found == []


def test_servers_listen_locally_by_default():
    settings = Settings(_env_file=None)
    assert settings.host == "127.0.0.1"
    assert settings.public_demo_host == "127.0.0.1"
    run = (ROOT / "run.bat").read_text(encoding="utf-8")
    assert "0.0.0.0" not in run
    assert "0.0.0.0" not in (ROOT / "run_public.bat").read_text(encoding="utf-8")


def test_scripts_never_inject_html():
    pattern = re.compile(r"\.(inner|outer)HTML\s*\+?=|insertAdjacentHTML\(|document\.write\(")
    found = [f"{path.name}:{n}" for path in (ROOT / "frontend" / "static" / "js").rglob("*.js")
             for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if pattern.search(line)]
    assert found == []


def test_renderer_ignores_foreign_host_even_without_the_check(migrated_env, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setenv("ALLOWED_HOSTS", "*")
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        demo = create_demo(client, create_business(client)["id"], template="cafe")
        asset = upload(client, demo["id"], png()).json()
        spec = detail(client, demo["id"])["site_spec"]
        section(spec, "hero")["content"]["image"] = asset["id"]
        evil = client.post(f"/api/demo-studio/demos/{demo['id']}/preview", json={"spec": spec},
                           headers={"host": "evil.test'; script-src *"})
        assert evil.status_code == 200 and "script-src *" not in evil.json()["html"]
