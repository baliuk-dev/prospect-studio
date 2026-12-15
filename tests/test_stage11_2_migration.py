"""Stage 11.2: migration 0009 (additive, backfills the coverage, reversible), old database."""
import json
import sqlite3

import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.crm_data import create_lead, error_code
from tests.helpers import head_revision, make_alembic_config

OLD_TABLES = ("businesses", "contacts", "jobs", "lead_scores", "tags")
NEW_TABLES = ("campaigns", "campaign_runs", "search_coverage", "import_batches")


def tables(path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_0009_follows_0008():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0009").down_revision == "0008"
    assert len(script.get_heads()) == 1 and head_revision() >= "0009"


def test_0009_is_additive_backfills_coverage_and_is_reversible(env):
    settings = get_settings()
    settings.ensure_directories()
    cfg = make_alembic_config(settings.effective_database_url)
    command.upgrade(cfg, "0008")
    path = settings.sqlite_path
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO geo_places (id, katottg_code, level, name, name_search, "
                     "name_sort, is_active, created_at, updated_at) VALUES (1, 'UA1', 4, "
                     "'Львів', 'львів', 'львів', 1, '2026-01-01', '2026-01-01')")
        conn.execute("INSERT INTO geo_places (id, katottg_code, level, name, name_search, "
                     "name_sort, is_active, created_at, updated_at) VALUES (2, 'UA2', 4, "
                     "'Яворів', 'яворів', 'яворів', 1, '2026-01-01', '2026-01-01')")
        cafe = conn.execute("SELECT id FROM categories WHERE slug='cafe'").fetchone()[0]
        cursor = json.dumps({"units": [[1, cafe], [2, cafe]], "next": 1})
        conn.execute("INSERT INTO jobs (type, status, payload, cursor, progress_total, "
                     "progress_done, found_count, processed_count, duplicate_count, "
                     "error_count, attempts, cancel_requested, pause_requested, created_at, "
                     "finished_at) VALUES ('DISCOVERY', 'CANCELLED', '{}', ?, 2, 1, "
                     "0, 0, 0, 0, 1, 0, 0, '2026-01-01', '2026-01-02 10:00:00')",
                     (cursor,))
        conn.execute("INSERT INTO businesses (name, name_normalized, crm_status, priority, "
                     "is_deleted, created_at, updated_at) VALUES ('Кава', 'кава', 'NEW', "
                     "'MEDIUM', 0, '2026-01-01', '2026-01-01')")
    before = tables(path)
    command.upgrade(cfg, "0009")
    after = tables(path)
    assert after - before == set(NEW_TABLES)
    with sqlite3.connect(path) as conn:
        sql = "SELECT place_id, category_id, searches FROM search_coverage"
        rows = conn.execute(sql).fetchall()
        assert rows == [(1, cafe, 1)]  # only the finished unit of the job
        assert conn.execute("SELECT name FROM businesses").fetchall() == [("Кава",)]
    command.downgrade(cfg, "0008")
    assert tables(path) == before
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT name FROM businesses").fetchall() == [("Кава",)]
    command.upgrade(cfg, "head")
    assert set(NEW_TABLES) <= tables(path)


@pytest.fixture()
def old_client(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0008")
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_on_a_0008_database_the_new_features_explain_the_upgrade(old_client):
    lead = create_lead(old_client, "Кава")
    assert old_client.get(f"/api/crm/leads/{lead['id']}").status_code == 200
    for method, path, kwargs in (
        ("get", "/api/campaigns", {}),
        ("post", "/api/campaigns", {"json": {"name": "x", "place_ids": [1], "category_ids": [1]}}),
        ("get", "/api/coverage", {}),
        ("get", "/api/imports", {}),
        ("post", "/api/imports", {"files": {"file": ("a.csv", b"name\nx\n", "text/csv")}}),
    ):
        response = getattr(old_client, method)(path, **kwargs)
        assert response.status_code == 503, (path, response.text)
        assert error_code(response) == "schema_outdated"
        assert "1.2.0" in response.json()["error"]["message"]
    for path in ("/lead-finder/campaigns", "/lead-finder/coverage", "/leads/import"):
        page = old_client.get(path)
        assert page.status_code == 200 and "alembic upgrade head" in page.text
    # discovery keeps working (no coverage table: record_search is a no-op)
    assert old_client.get("/lead-finder").status_code == 200
