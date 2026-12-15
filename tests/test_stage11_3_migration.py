"""Stage 11.3: migration 0010 (three nullable columns, two tables, starter texts,
reversible) and the app on a 0009 database."""
import sqlite3

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.crm_data import create_lead, error_code
from tests.helpers import head_revision, make_alembic_config

NEW_TABLES = ("message_templates", "sales_arguments")
NEW_COLUMNS = ("channel", "direction", "outcome")


def tables(path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def columns(path, table) -> list[str]:
    with sqlite3.connect(path) as conn:
        return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def test_0010_follows_0009():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0010").down_revision == "0009"
    assert len(script.get_heads()) == 1 and head_revision() >= "0010"


def test_0010_keeps_old_interactions_and_is_reversible(env):
    settings = get_settings()
    settings.ensure_directories()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0009")
    path = settings.sqlite_path
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO businesses (id, name, name_normalized, crm_status, priority, "
                     "is_deleted, created_at, updated_at) VALUES (1, 'Кава', 'кава', 'NEW', "
                     "'MEDIUM', 0, '2026-01-01', '2026-01-01')")
        conn.execute("INSERT INTO interactions (business_id, kind, text, occurred_at, "
                     "created_at, updated_at) VALUES (1, 'CALL', 'Дзвонив', '2026-01-02', "
                     "'2026-01-02', '2026-01-02')")
    old_columns = columns(path, "interactions")
    before = tables(path)
    command.upgrade(cfg, "0010")
    assert tables(path) - before == set(NEW_TABLES)
    assert columns(path, "interactions") == old_columns + list(NEW_COLUMNS)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT kind, text, channel, direction, outcome FROM interactions"
                            ).fetchall() == [("CALL", "Дзвонив", None, None, None)]
        assert conn.execute("SELECT count(*) FROM message_templates").fetchone()[0] == 5
        generic, niche = conn.execute(
            "SELECT count(*) - count(category_id), count(category_id) FROM sales_arguments"
        ).fetchone()
        assert generic == 7 and niche == 15  # one per built-in category
    command.downgrade(cfg, "0009")
    assert tables(path) == before
    assert columns(path, "interactions") == old_columns
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT kind, text FROM interactions").fetchall() == \
            [("CALL", "Дзвонив")]
    command.upgrade(cfg, "head")
    assert set(NEW_TABLES) <= tables(path)


def test_0010_offline_sql_mode(env, capsys):
    settings = get_settings()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0009:0010", sql=True)
    out = capsys.readouterr().out
    assert "ALTER TABLE interactions ADD COLUMN channel" in out
    assert "CREATE TABLE message_templates" in out


@pytest.fixture()
def old_client(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0009")
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_on_a_0009_database_crm_works_and_new_features_explain_the_upgrade(old_client):
    lead = create_lead(old_client, "Кава", phone="050 321 54 76", note="Перша нотатка")
    url = f"/api/crm/leads/{lead['id']}"
    added = old_client.post(f"{url}/interactions", json={"kind": "CALL", "text": "Дзвінок"})
    assert added.status_code == 201 and added.json()["channel"] is None
    card = old_client.get(url)
    assert card.status_code == 200 and len(card.json()["interactions"]) == 2
    item = added.json()["id"]
    assert old_client.patch(f"/api/crm/interactions/{item}",
                            json={"text": "Дзвінок 2"}).status_code == 200
    with_channel = old_client.post(f"{url}/interactions",
                                   json={"kind": "CALL", "text": "x", "channel": "PHONE"})
    assert with_channel.status_code == 503 and error_code(with_channel) == "schema_outdated"
    for method, path, kwargs in (
        ("get", "/api/comms/templates", {}),
        ("post", "/api/comms/templates", {"json": {"name": "x", "body": "y"}}),
        ("get", "/api/comms/arguments", {}),
        ("get", f"{url}/compose", {}),
        ("get", f"{url}/brief", {}),
        ("post", f"{url}/outreach", {"json": {"channel": "PHONE", "outcome": "NO_ANSWER"}}),
    ):
        response = getattr(old_client, method)(path, **kwargs)
        assert response.status_code == 503, (path, response.text)
        assert "1.3.0" in response.json()["error"]["message"]
    # the profile lives in app_settings: it works on any database version
    assert old_client.put("/api/comms/profile", json={"name": "Олена"}).status_code == 200
    for path in ("/settings/templates", "/settings/arguments"):
        page = old_client.get(path)
        assert page.status_code == 200 and "alembic upgrade head" in page.text
    assert old_client.get(f"/leads/{lead['id']}").status_code == 200
    export = old_client.post("/api/exports/leads", json={"mode": "all"})
    assert export.status_code == 200, export.text  # the Excel export reads interactions
    assert old_client.delete(f"/api/crm/interactions/{item}").status_code == 204
