from sqlalchemy import create_engine, text

import app.models  # noqa: F401  (registers all models on Base.metadata)
from app.core.config import get_settings
from app.core.templating import format_filesize, format_number
from app.database.base import Base
from tests.helpers import head_revision


def kpi_map(body: dict) -> dict:
    return {kpi["key"]: kpi for kpi in body["kpis"]}


def run_sql(*statements: str) -> None:
    engine = create_engine(get_settings().effective_database_url)
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))
    finally:
        engine.dispose()


def test_dashboard_on_a_fresh_database(client):
    body = client.get("/api/dashboard").json()

    assert body["system"]["database_ok"] is True
    assert body["system"]["migrations"] == "applied"
    assert body["system"]["revision"] == head_revision()
    assert body["system"]["tables_count"] == len(Base.metadata.tables)
    assert len(body["modules"]) == 9  # 11.4 added "Мій день", 11.5 "Пропозиції"

    kpis = kpi_map(body)
    # All KPI tables exist after `alembic upgrade head` (demo_sites since stage 9).
    assert kpis["leads_total"]["value"] == 0
    assert kpis["active_jobs"]["value"] == 0
    assert kpis["confirmed_no_website"]["value"] == 0
    assert kpis["website_not_found"]["value"] == 0
    assert kpis["needs_verification"]["value"] == 0
    assert kpis["demo_sites"]["value"] == 0
    assert kpis["demo_sites"]["hint"] == "Створені персональні демо"


def test_kpis_count_real_rows(client):
    now = "2026-11-02 10:00:00"
    run_sql(
        "INSERT INTO businesses (name, name_normalized, is_deleted, created_at, updated_at) "
        f"VALUES ('A', 'a', 0, '{now}', '{now}'), ('B', 'b', 0, '{now}', '{now}'), "
        f"('C', 'c', 0, '{now}', '{now}')",
        "INSERT INTO jobs (type, status, progress_total, progress_done, found_count, "
        "processed_count, duplicate_count, error_count, attempts, cancel_requested, "
        f"pause_requested, created_at) VALUES ('DISCOVERY', 'RUNNING', 0, 0, 0, 0, 0, 0, 1, 0, 0, '{now}'), "
        f"('DISCOVERY', 'COMPLETED', 0, 0, 0, 0, 0, 0, 1, 0, 0, '{now}')",
    )

    kpis = kpi_map(client.get("/api/dashboard").json())
    assert kpis["leads_total"]["value"] == 3
    assert kpis["active_jobs"]["value"] == 1


def test_website_kpis_count_website_status(client):
    # website_status exists since migration 0004 (stage 6), so the KPIs are live.
    now = "2026-11-03 10:00:00"
    run_sql(
        "INSERT INTO businesses (name, name_normalized, is_deleted, website_status, "
        "created_at, updated_at) VALUES "
        f"('A', 'a', 0, 'MANUAL_CONFIRMED_NO_WEBSITE', '{now}', '{now}'), "
        f"('B', 'b', 0, 'WEBSITE_NOT_FOUND', '{now}', '{now}'), "
        f"('C', 'c', 0, 'WEBSITE_NOT_FOUND', '{now}', '{now}'), "
        f"('D', 'd', 0, 'UNCERTAIN', '{now}', '{now}'), "
        f"('E', 'e', 0, NULL, '{now}', '{now}')",
    )
    kpis = kpi_map(client.get("/api/dashboard").json())
    assert kpis["confirmed_no_website"]["value"] == 1
    assert kpis["website_not_found"]["value"] == 2
    assert kpis["needs_verification"]["value"] == 1


def test_kpi_is_unavailable_when_the_table_is_missing(env):
    # A database still at 0005 has no demo_sites table: that KPI must stay unavailable.
    from alembic import command
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.helpers import make_alembic_config

    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0005")
    with TestClient(create_app()) as test_client:
        kpis = kpi_map(test_client.get("/api/dashboard").json())
    assert kpis["demo_sites"]["value"] is None
    assert "Етапу 9" in kpis["demo_sites"]["hint"]
    assert kpis["leads_total"]["value"] == 0


def test_demo_sites_kpi_counts_demos(client):
    lead = client.post("/api/crm/leads", json={"name": "Кава"}).json()
    client.post("/api/demo-studio/demos", json={"business_id": lead["id"],
                                                "designs": ["apple_glass", "premium_dark"]})
    kpis = kpi_map(client.get("/api/dashboard").json())
    assert kpis["demo_sites"]["value"] == 2


def test_dashboard_without_migrations(env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        body = test_client.get("/api/dashboard").json()

    assert body["system"]["database_ok"] is True
    assert body["system"]["migrations"] == "not_applied"
    assert body["system"]["revision"] is None


def test_filesize_formatting():
    assert format_filesize(None) == "—"
    assert format_filesize(512) == "512 Б"
    assert format_filesize(2048) == "2.0 КБ"
    assert format_filesize(5 * 1024 * 1024) == "5.0 МБ"


def test_number_formatting():
    assert format_number(None) == "—"
    assert format_number(0) == "0"
    assert format_number(1234567) == "1\u00a0234\u00a0567"

