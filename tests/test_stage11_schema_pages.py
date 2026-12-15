"""Stage 11.1 on an old (0007) database, the new pages, and the Excel columns.

Before `alembic upgrade head` the app keeps working: the lead list, cards, reports and
exports are served without scores or tags, the new features answer 503 schema_outdated
with the upgrade command, and the pages explain it instead of failing.
"""
import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.crm_data import create_lead, error_code
from tests.helpers import head_revision, make_alembic_config
from tests.report_data import body_rows, export, rows, workbook


@pytest.fixture()
def old_client(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0007")
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def assert_outdated(response):
    assert response.status_code == 503, response.text
    assert error_code(response) == "schema_outdated"
    message = response.json()["error"]["message"]
    assert "1.1.0" in message and "alembic upgrade head" in message


def test_the_lead_list_and_card_work_on_a_0007_database(old_client):
    lead = create_lead(old_client, "Кава", phone="067 123 45 67")
    body = old_client.get("/api/crm/leads").json()
    assert body["total"] == 1
    assert body["items"][0]["score"] is None and body["items"][0]["tags"] == []
    card = old_client.get(f"/api/crm/leads/{lead['id']}").json()
    assert card["score_detail"] is None and card["tags"] == []
    patched = old_client.patch(f"/api/crm/leads/{lead['id']}", json={"crm_status": "TO_CONTACT"})
    assert patched.status_code == 200
    found = old_client.get("/api/crm/quick-search", params={"q": "Кава"}).json()
    assert found["ready"] is False and [item["name"] for item in found["leads"]] == ["Кава"]
    status = old_client.get("/api/scoring/status")
    assert status.status_code == 200 and status.json()["ready"] is False


def test_new_features_explain_the_upgrade_on_a_0007_database(old_client):
    lead = create_lead(old_client, "Кава")
    for method, path, kwargs in (
        ("get", "/api/crm/leads", {"params": {"sort": "score"}}),
        ("get", "/api/crm/leads", {"params": {"score_tier": "HOT"}}),
        ("get", "/api/crm/leads", {"params": {"score_min": 50}}),
        ("get", "/api/crm/leads", {"params": {"tag": "1"}}),
        ("get", "/api/crm/leads/ids", {"params": {"tag": "none"}}),
        ("get", "/api/crm/tags", {}),
        ("post", "/api/crm/tags", {"json": {"name": "VIP"}}),
        ("post", f"/api/crm/leads/{lead['id']}/tags", {"json": {"name": "VIP"}}),
        ("post", "/api/crm/leads/bulk/tags", {"json": {"business_ids": [lead["id"]], "tag_id": 1}}),
        ("get", "/api/crm/views", {}),
        ("post", "/api/crm/views", {"json": {"name": "Нові"}}),
        ("get", "/api/scoring/rules", {}),
        ("put", "/api/scoring/rules", {"json": {}}),
        ("post", "/api/scoring/recalculate", {}),
        ("get", f"/api/scoring/leads/{lead['id']}", {}),
        ("get", "/api/reports", {"params": {"score_tier": "HOT"}}),
    ):
        assert_outdated(getattr(old_client, method)(path, **kwargs))


def test_pages_and_exports_on_a_0007_database(old_client):
    create_lead(old_client, "Кава", phone="067 123 45 67")
    for path in ("/", "/leads", "/leads/1", "/settings", "/settings/scoring",
                 "/settings/backups", "/reports"):
        page = old_client.get(path)
        assert page.status_code == 200, path
        assert 'data-stage11="off"' in page.text, path
    scoring_page = old_client.get("/settings/scoring").text
    assert "alembic upgrade head" in scoring_page
    assert 'id="dash-top-leads"' not in old_client.get("/").text
    sheet = workbook(export(old_client))["Ліди"]
    header = rows(sheet)[0]
    record = dict(zip(header, body_rows(sheet)[0], strict=True))
    assert record["Бал"] is None and record["Група оцінки"] is None and record["Мітки"] is None
    assert_outdated(export(old_client, {"mode": "filtered"}, score_tier="HOT"))
    # backups work on any version
    listed = old_client.get("/api/backups").json()
    assert listed["current_revision"] == "0007" and listed["head_revision"] == head_revision()


def test_the_new_pages_render(client):
    for path, marker in (("/settings/scoring", 'id="sc-root"'),
                         ("/settings/backups", 'id="bk-rows"'),
                         ("/", 'id="dash-top-leads"')):
        page = client.get(path)
        assert page.status_code == 200 and marker in page.text, path
        assert 'data-stage11="on"' in page.text
    settings_page = client.get("/settings").text
    assert 'href="/settings/scoring"' in settings_page and 'href="/settings/backups"' in settings_page
    base = client.get("/leads").text
    assert "/static/js/command-palette.js" in base and "data-cmdk-open" in base
    for script in ("command-palette.js", "settings-scoring.js", "settings-backups.js"):
        assert client.get(f"/static/js/{script}").status_code == 200
    assert "ВІДНОВИТИ" in client.get("/settings/backups").text
    lead = create_lead(client, "Кава")
    assert 'id="lc-score"' in client.get(f"/leads/{lead['id']}").text


def test_crm_meta_has_tiers_and_tag_colours(client):
    page = client.get("/leads").text
    for text in ('"stage11": true', '"HOT"', '"Гарячий"', '"teal"'):
        assert text in page, text


def test_excel_export_has_score_and_tags(client):
    lead = create_lead(client, "Кава", phone="067 123 45 67")
    other = create_lead(client, "Клієнт", crm_status="CLIENT")
    client.post(f"/api/crm/leads/{lead['id']}/tags", json={"name": "VIP"})
    client.post(f"/api/crm/leads/{lead['id']}/tags", json={"name": "Березень"})
    sheet = workbook(export(client))["Ліди"]
    header = rows(sheet)[0]
    assert header.index("Бал") == header.index("Пріоритет") + 1
    assert header.index("Мітки") == header.index("Група оцінки") + 1
    by_id = {row[0]: dict(zip(header, row, strict=True)) for row in body_rows(sheet)}
    assert (by_id[lead["id"]]["Бал"], by_id[lead["id"]]["Група оцінки"]) == (20, "Холодний")
    assert by_id[lead["id"]]["Мітки"] == "VIP, Березень"  # by name, as in the list
    assert (by_id[other["id"]]["Бал"], by_id[other["id"]]["Група оцінки"]) == (None, "Виключено")
    filtered = workbook(export(client, {"mode": "filtered"}, score_tier="EXCLUDED"))["Ліди"]
    assert [row[0] for row in body_rows(filtered)] == [other["id"]]
    summary = workbook(export(client, {"mode": "filtered"}, score_min=10))["Підсумок"]
    assert any("Бал від" in str(cell) for row in rows(summary) for cell in row if cell)
