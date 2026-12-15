"""CRM block of the dashboard: real numbers, merged businesses excluded."""
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.database.session import dispose_engine, get_session_factory, init_engine
from app.models import Business
from app.models.mixins import utcnow
from app.services.dashboard import build_dashboard
from tests.crm_data import add_reminder, create_lead, hours, noon_offset, set_status
from tests.helpers import make_alembic_config
from tests.verification_jobs_data import add_business


def test_dashboard_crm_numbers(client):
    offset = noon_offset()
    new = create_lead(client, "Новий")
    contacted = create_lead(client, "У роботі", priority="HIGH")
    client_lead = create_lead(client, "Клієнт", priority="URGENT")
    rejected = create_lead(client, "Відмова")
    blocked = create_lead(client, "Заборона")
    set_status(client, contacted["id"], "CONTACTED")
    set_status(client, client_lead["id"], "CLIENT")
    set_status(client, blocked["id"], "DO_NOT_CONTACT")
    set_status(client, rejected["id"], "REJECTED")
    now = utcnow()
    add_reminder(client, new["id"], now - hours(1))
    add_reminder(client, contacted["id"], now + hours(2))
    add_reminder(client, contacted["id"], now + hours(20))

    body = client.get("/api/dashboard", params={"tz_offset": offset}).json()
    crm = body["crm"]
    assert (crm["total"], crm["new"], crm["in_work"], crm["clients"], crm["rejected"],
            crm["do_not_contact"]) == (5, 1, 1, 1, 1, 1)
    assert {item["key"]: item["count"] for item in crm["statuses"]}["CONTACTED"] == 1
    assert [item["key"] for item in crm["priorities"]] == ["URGENT", "HIGH", "MEDIUM", "LOW"]
    assert {item["key"]: item["count"] for item in crm["priorities"]} == {
        "URGENT": 1, "HIGH": 1, "MEDIUM": 3, "LOW": 0}
    counts = (crm["overdue_reminders"], crm["today_reminders"], crm["upcoming_reminders"])
    assert counts == (1, 1, 1)
    assert crm["recent_activity"][0]["business_name"]
    assert client.get("/api/crm/summary", params={"tz_offset": offset}).json()["total"] == 5

    page = client.get("/").text
    assert "CRM · ліди" in page
    assert 'href="/leads/agenda?scope=overdue"' in page


def test_leads_total_excludes_merged_businesses(client):
    with get_session_factory()() as session:
        keep = add_business(session, "Кава на розі")
        drop = add_business(session, "Кава на розі", phone=None)
        row = session.get(Business, drop.id)
        row.is_deleted, row.merged_into_id = True, keep.id
        session.commit()

    body = client.get("/api/dashboard").json()
    kpis = {kpi["key"]: kpi["value"] for kpi in body["kpis"]}
    assert kpis["leads_total"] == 1
    assert body["crm"]["total"] == 1


def test_dashboard_without_crm_tables(env):
    """A database at revision 0004 (stage 6): no CRM block, nothing breaks."""
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0004")
    dispose_engine()
    init_engine(settings.effective_database_url)
    with get_session_factory()() as db:
        assert build_dashboard(db).crm is None
    dispose_engine()

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        response = test_client.get("/")
        assert response.status_code == 200
        assert "після міграції" in response.text
        assert test_client.get("/api/dashboard").json()["crm"] is None
        assert test_client.get("/leads").status_code == 200
