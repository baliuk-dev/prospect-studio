"""Stage 11.6: migration 0013 (publications and feedback, reversible) and the app on a 0012
database: Demo Studio and the CRM keep working, publishing explains the upgrade."""
import sqlite3

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.crm_data import error_code
from tests.demo_data import create_business, create_demo
from tests.helpers import head_revision, make_alembic_config

NEW_TABLES = {"demo_publications", "demo_feedback"}


def tables(path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_0013_follows_0012():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0013").down_revision == "0012"
    assert len(script.get_heads()) == 1 and head_revision() >= "0013"


def test_0013_adds_two_tables_and_is_reversible(env):
    settings = get_settings()
    settings.ensure_directories()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0012")
    path = settings.sqlite_path
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO businesses (id, name, name_normalized, crm_status, priority, "
                     "is_deleted, created_at, updated_at) VALUES (1, 'Кава', 'кава', 'NEW', "
                     "'MEDIUM', 0, '2026-01-01', '2026-01-01')")
    before = tables(path)
    command.upgrade(cfg, "0013")
    assert tables(path) - before == NEW_TABLES
    with sqlite3.connect(path) as conn:
        indexes = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name LIKE 'demo_%'")}
        assert {"ix_demo_publications_token", "ix_demo_feedback_remote_uid"} <= indexes
        unique = conn.execute("SELECT sql FROM sqlite_master WHERE name = "
                              "'ix_demo_publications_token'").fetchone()[0]
        assert "UNIQUE" in unique.upper()
    command.downgrade(cfg, "0012")
    assert tables(path) == before
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT name FROM businesses").fetchall() == [("Кава",)]
    command.upgrade(cfg, "head")
    assert NEW_TABLES <= tables(path)


def test_0013_offline_sql_mode(env, capsys):
    settings = get_settings()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0012:0013", sql=True)
    out = capsys.readouterr().out
    assert "CREATE TABLE demo_publications" in out and "CREATE TABLE demo_feedback" in out


@pytest.fixture()
def old_client(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0012")
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_on_a_0012_database_demos_work_and_publishing_explains_the_upgrade(old_client):
    lead = create_business(old_client, "Кав'ярня «Ранок»")
    demo = create_demo(old_client, lead["id"])
    url = f"/api/demo-studio/demos/{demo['id']}/publication"
    for method, path, kwargs in (
        ("get", url, {}),
        ("post", url, {"json": {}}),
        ("patch", url, {"json": {"feedback_enabled": False}}),
        ("delete", url, {}),
        ("get", "/api/publishing/publications", {}),
        ("post", "/api/publishing/import", {}),
        ("get", "/api/feedback", {}),
        ("post", "/api/feedback/1/accept", {"json": {}}),
        ("post", "/api/feedback/1/spam", {}),
        ("get", "/api/analytics", {}),
    ):
        response = getattr(old_client, method)(path, **kwargs)
        assert response.status_code == 503, (method, path, response.text)
        assert error_code(response) == "schema_outdated"
        assert "1.6.0" in response.json()["error"]["message"]
    # the server status and the public address live outside the new tables
    status = old_client.get("/api/publishing/status")
    assert status.status_code == 200 and status.json()["running"] is False
    assert old_client.get("/api/publishing/settings").status_code == 200
    page = old_client.get("/demo-studio/public")
    assert page.status_code == 200 and "alembic upgrade head" in page.text
    page = old_client.get("/reports/analytics")
    assert page.status_code == 200 and "alembic upgrade head" in page.text
    assert 'id="an-report"' not in page.text
    # the goals are app_settings: readable and writable on any version
    assert old_client.put("/api/analytics/goals", json={"demos": 5}).status_code == 200
    assert old_client.get("/api/analytics/goals").json()["demos"] == 5
    for path in ("/demo-studio", f"/demo-studio/{demo['id']}", "/leads", "/proposals", "/reports"):
        assert old_client.get(path).status_code == 200, path
    # Demo Studio itself is untouched: edit, export and delete still work
    assert old_client.get(f"/api/demo-studio/demos/{demo['id']}").status_code == 200
    exported = old_client.get(f"/api/demo-studio/demos/{demo['id']}/export")
    assert exported.status_code == 200, exported.text
    assert old_client.delete(f"/api/demo-studio/demos/{demo['id']}?confirm=true").status_code == 200
