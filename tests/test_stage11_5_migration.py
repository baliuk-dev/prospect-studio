"""Stage 11.5: migration 0012 (five new tables, an example catalog, reversible) and the app
on a 0011 database: CRM and Demo Studio keep working, the sales features explain the upgrade."""
import json
import re
import sqlite3

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.crm_data import create_lead, error_code, set_status
from tests.helpers import head_revision, make_alembic_config

NEW_TABLES = {"service_catalog", "deals", "proposals", "proposal_items",
              "proposal_status_history"}


def tables(path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_0012_follows_0011():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0012").down_revision == "0011"
    assert len(script.get_heads()) == 1 and head_revision() >= "0012"


def test_0012_adds_tables_with_a_catalog_and_is_reversible(env):
    settings = get_settings()
    settings.ensure_directories()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0011")
    path = settings.sqlite_path
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO businesses (id, name, name_normalized, crm_status, priority, "
                     "is_deleted, created_at, updated_at) VALUES (1, 'Кава', 'кава', 'NEW', "
                     "'MEDIUM', 0, '2026-01-01', '2026-01-01')")
    before = tables(path)
    command.upgrade(cfg, "0012")
    assert tables(path) - before == NEW_TABLES
    with sqlite3.connect(path) as conn:
        catalog = conn.execute("SELECT kind, price_minor, currency, billing, is_active "
                               "FROM service_catalog ORDER BY position").fetchall()
        assert [row[0] for row in catalog] == ["PACKAGE", "PACKAGE", "SERVICE", "EXTRA", "EXTRA"]
        assert all(isinstance(row[1], int) and row[1] > 0 and row[2] == "UAH" and row[4] == 1
                   for row in catalog)
        assert [row[3] for row in catalog].count("MONTHLY") == 1
        includes = conn.execute("SELECT includes FROM service_catalog WHERE position = 0")
        assert len(json.loads(includes.fetchone()[0])) == 4
        conn.execute("INSERT INTO deals (business_id, title, stage, amount_minor, currency, "
                     "created_at, updated_at) VALUES (1, 'Сайт', 'NEW', 800000, 'UAH', "
                     "'2026-01-02', '2026-01-02')")
    command.downgrade(cfg, "0011")
    assert tables(path) == before
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT name FROM businesses").fetchall() == [("Кава",)]
    command.upgrade(cfg, "head")
    assert NEW_TABLES <= tables(path)
    with sqlite3.connect(path) as conn:  # the examples come back once, the old deal is gone
        assert conn.execute("SELECT count(*) FROM service_catalog").fetchone()[0] == 5
        assert conn.execute("SELECT count(*) FROM deals").fetchone()[0] == 0


def test_0012_offline_sql_mode(env, capsys):
    settings = get_settings()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0011:0012", sql=True)
    out = capsys.readouterr().out
    assert "CREATE TABLE service_catalog" in out and "CREATE TABLE proposals" in out
    assert len(re.findall(r"INSERT INTO service_catalog", out)) >= 1
    assert "Хостинг на рік" in out


@pytest.fixture()
def old_client(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0011")
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_on_a_0011_database_crm_works_and_sales_explain_the_upgrade(old_client):
    lead = create_lead(old_client, "Кава", phone="050 321 54 76")
    url = f"/api/crm/leads/{lead['id']}"
    set_status(old_client, lead["id"], "INTERESTED")
    assert old_client.post(f"{url}/interactions",
                           json={"kind": "CALL", "text": "Дзвінок"}).status_code == 201
    for method, path, kwargs in (
        ("get", "/api/services", {}),
        ("post", "/api/services", {"json": {"name": "x", "price_minor": 100}}),
        ("get", "/api/deals", {}),
        ("post", "/api/deals", {"json": {"business_id": lead["id"]}}),
        ("get", "/api/proposals", {}),
        ("post", "/api/proposals", {"json": {"business_id": lead["id"]}}),
        ("get", "/api/proposals/1", {}),
        ("get", f"{url}/sales", {}),
    ):
        response = getattr(old_client, method)(path, **kwargs)
        assert response.status_code == 503, (path, response.text)
        assert error_code(response) == "schema_outdated"
        assert "1.5.0" in response.json()["error"]["message"]
    # proposal defaults live in app_settings, which exists on every version
    assert old_client.get("/api/sales/settings").status_code == 200
    for path in ("/proposals", "/proposals/deals", "/proposals/services", "/proposals/1"):
        page = old_client.get(path)
        assert page.status_code == 200 and "alembic upgrade head" in page.text, path
    printed = old_client.get("/proposals/1/print")
    assert printed.status_code == 503 and "alembic upgrade head" in printed.text
    card = old_client.get(f"/leads/{lead['id']}")
    assert card.status_code == 200 and '"sales": false' in card.text
    assert old_client.get("/leads").status_code == 200
    assert old_client.get(url).json()["crm_status"] == "INTERESTED"
    # bulk demo generation needs only Demo Studio tables, so it works on 0011 too
    bulk = old_client.post("/api/demo-studio/bulk", json={"business_ids": [lead["id"], 999]})
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["created"] == 1 and bulk.json()["skipped_missing"] == 1
