"""Stage 11.4: migration 0011 (four new tables, an example sequence, reversible) and the app
on a 0010 database: CRM keeps working, the new features explain the upgrade."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.crm_data import add_reminder, create_lead, error_code, set_status
from tests.helpers import head_revision, make_alembic_config

NEW_TABLES = {"sequences", "sequence_steps", "sequence_enrollments", "notifications"}


def tables(path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_0011_follows_0010():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0011").down_revision == "0010"
    assert len(script.get_heads()) == 1 and head_revision() >= "0011"


def test_0011_adds_tables_with_an_example_and_is_reversible(env):
    settings = get_settings()
    settings.ensure_directories()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0010")
    path = settings.sqlite_path
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO businesses (id, name, name_normalized, crm_status, priority, "
                     "is_deleted, created_at, updated_at) VALUES (1, 'Кава', 'кава', 'NEW', "
                     "'MEDIUM', 0, '2026-01-01', '2026-01-01')")
        conn.execute("INSERT INTO interactions (business_id, kind, text, occurred_at, "
                     "created_at, updated_at) VALUES (1, 'CALL', 'Дзвонив', '2026-01-02', "
                     "'2026-01-02', '2026-01-02')")
    before = tables(path)
    command.upgrade(cfg, "0011")
    assert tables(path) - before == NEW_TABLES
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT id, is_active, stop_on_reply FROM sequences").fetchall() == \
            [(1, 1, 1)]
        steps = conn.execute("SELECT position, delay_days, channel, template_id IS NOT NULL "
                             "FROM sequence_steps ORDER BY position").fetchall()
        assert steps == [(0, 0, "PHONE", 1), (1, 2, "VIBER", 1), (2, 4, "VIBER", 1)]
        conn.execute("INSERT INTO notifications (kind, title, channels, created_at) "
                     "VALUES ('SYSTEM', 'x', 'browser', '2026-01-03')")
        assert conn.execute("SELECT name FROM businesses").fetchall() == [("Кава",)]
    command.downgrade(cfg, "0010")
    assert tables(path) == before
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT kind, text FROM interactions").fetchall() == \
            [("CALL", "Дзвонив")]
    command.upgrade(cfg, "head")
    assert NEW_TABLES <= tables(path)
    with sqlite3.connect(path) as conn:  # the example comes back once, not twice
        assert conn.execute("SELECT count(*) FROM sequences").fetchone()[0] == 1


def test_0011_offline_sql_mode(env, capsys):
    settings = get_settings()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0010:0011", sql=True)
    out = capsys.readouterr().out
    assert "CREATE TABLE sequences" in out and "CREATE TABLE notifications" in out


@pytest.fixture()
def old_client(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0010")
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_on_a_0010_database_crm_works_and_new_features_explain_the_upgrade(old_client):
    lead = create_lead(old_client, "Кава", phone="050 321 54 76")
    url = f"/api/crm/leads/{lead['id']}"
    # the hooks of sequences are no-ops on an old database
    assert old_client.post(f"{url}/interactions",
                           json={"kind": "CALL", "text": "Дзвінок"}).status_code == 201
    outreach = old_client.post(f"{url}/outreach", json={"channel": "PHONE", "direction": "INBOUND",
                                                        "outcome": "REPLIED"})
    assert outreach.status_code in (200, 201), outreach.text
    set_status(old_client, lead["id"], "INTERESTED")
    add_reminder(old_client, lead["id"], datetime.now(timezone.utc) + timedelta(hours=1))
    for method, path, kwargs in (
        ("get", "/api/sequences", {}),
        ("post", "/api/sequences", {"json": {"name": "x", "steps": [
            {"channel": "PHONE", "title": "y"}]}}),
        ("post", "/api/sequences/1/enroll", {"json": {"business_ids": [lead["id"]]}}),
        ("get", f"{url}/sequence", {}),
        ("get", "/api/notifications", {}),
        ("post", "/api/notifications/read", {"json": {"all": True}}),
    ):
        response = getattr(old_client, method)(path, **kwargs)
        assert response.status_code == 503, (path, response.text)
        assert error_code(response) == "schema_outdated"
        assert "1.4.0" in response.json()["error"]["message"]
    today = old_client.get("/api/today")
    assert today.status_code == 200, today.text
    data = today.json()
    assert data["stage11"] is False and data["counts"]["steps"] == 0
    assert data["counts"]["touches_today"] >= 1
    for path in ("/today", "/leads/sequences"):
        page = old_client.get(path)
        assert page.status_code == 200 and "alembic upgrade head" in page.text
    home = old_client.get("/")
    assert home.status_code == 200 and 'id="nt-bell"' not in home.text
    assert "/static/js/notifications.js" not in home.text
    card = old_client.get(f"/leads/{lead['id']}")
    assert card.status_code == 200 and "/static/js/lead-sequence.js" in card.text
    assert old_client.get("/leads").status_code == 200
