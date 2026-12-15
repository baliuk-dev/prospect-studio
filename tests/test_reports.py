"""Reports (stage 8): /api/reports numbers, periods, filters and the report's Excel file."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.errors import ValidationAppError
from app.database.session import get_session_factory
from app.models import Interaction
from app.models.mixins import utcnow
from app.services.reports.period import bucket_for, bucket_label, resolve_period, zone_label
from tests.crm_data import add_reminder, create_lead, error_code, hours, noon_offset, set_status
from tests.report_data import (
    column,
    insert_leads,
    key_values,
    rows,
    set_created,
    sheet_xml,
    update_business,
    workbook,
)
from tests.verification_jobs_data import add_business

UTC = timezone.utc


def report(client, **params) -> dict:
    response = client.get("/api/reports", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def by_key(items) -> dict:
    return {item["key"]: item["count"] for item in items}


def category(client, name: str) -> int:
    response = client.post("/api/categories",
                           json={"name_uk": name, "slug": f"cat-{abs(hash(name))}"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


# ---------- periods (pure functions) ----------

def test_custom_period_uses_local_day_bounds():
    period = resolve_period("custom", date_from=date(2026, 3, 10), date_to=date(2026, 3, 10),
                            tz_offset=-120)
    assert period.start == datetime(2026, 3, 9, 22, 0, tzinfo=UTC)
    assert period.end == datetime(2026, 3, 10, 22, 0, tzinfo=UTC)
    assert period.label == "10.03.2026"
    assert period.zone_label == "UTC+02:00"
    west = resolve_period("custom", date_from=date(2026, 3, 10), tz_offset=300)  # UTC-5
    assert west.start == datetime(2026, 3, 10, 5, 0, tzinfo=UTC) and west.end is None
    assert west.label == "Від 10.03.2026"


def test_preset_periods_end_today_and_include_today():
    now = datetime(2026, 3, 10, 21, 30, tzinfo=UTC)  # 23:30 in Kyiv (UTC+2)
    week = resolve_period("7d", tz_offset=-120, now=now)
    assert (week.date_from, week.date_to) == (date(2026, 3, 4), date(2026, 3, 10))
    assert week.start == datetime(2026, 3, 3, 22, 0, tzinfo=UTC)
    assert week.end == datetime(2026, 3, 10, 22, 0, tzinfo=UTC)
    later = resolve_period("today", tz_offset=-120, now=datetime(2026, 3, 10, 22, 30, tzinfo=UTC))
    assert later.date_from == date(2026, 3, 11)  # already the next local day
    assert resolve_period("30d", tz_offset=0, now=now).date_from == date(2026, 2, 9)
    assert resolve_period("90d", tz_offset=0, now=now).date_from == date(2025, 12, 11)
    assert resolve_period("all", tz_offset=0).is_all


@pytest.mark.parametrize("kwargs", [
    {"key": "year"},
    {"key": "custom"},
    {"key": "custom", "date_from": date(2026, 2, 1), "date_to": date(2026, 1, 1)},
    {"key": "custom", "date_from": date(1999, 1, 1)},
    {"key": "custom", "date_to": date(2101, 1, 1)},
])
def test_invalid_periods(kwargs):
    with pytest.raises(ValidationAppError):
        resolve_period(kwargs.pop("key"), tz_offset=0, **kwargs)


def test_buckets_and_labels():
    assert bucket_for(date(2026, 1, 1), date(2026, 1, 31)) == "day"
    assert bucket_for(date(2026, 1, 1), date(2026, 2, 1)) == "week"
    assert bucket_for(date(2026, 1, 1), date(2026, 12, 31)) == "month"
    assert bucket_for(date(2000, 1, 1), date(2026, 1, 1)) == "year"
    assert bucket_label(date(2026, 3, 2), "week") == "02.03–08.03"
    assert bucket_label(date(2026, 3, 1), "month") == "бер 2026"
    assert zone_label(-330) == "UTC+05:30" and zone_label(240) == "UTC-04:00"


# ---------- API ----------

def test_empty_database_report(client):
    body = report(client)
    assert body["overview"]["total"] == 0
    assert all(item["share"] is None for item in body["funnel"]["statuses"])
    assert body["geography"]["cities"] == [] and body["categories"]["items"] == []
    assert body["timeline"] == {"bucket": None, "points": []}
    assert body["activity"]["interactions_total"] == 0
    assert body["period"]["key"] == "all"
    assert body["filters"] == [{"label": "Період", "value": "Увесь час"}]
    assert any("Demo Studio" in note for note in body["notes"])
    wb = workbook(client.get("/api/reports/export"))
    assert "Загальне" in wb.sheetnames


def test_report_matches_dashboard(client):
    offset = noon_offset()
    leads = [create_lead(client, f"Лід {i}", phone=f"067123456{i}") for i in range(6)]
    set_status(client, leads[0]["id"], "CONTACTED")
    set_status(client, leads[1]["id"], "NEGOTIATION")
    set_status(client, leads[2]["id"], "CLIENT")
    set_status(client, leads[3]["id"], "DO_NOT_CONTACT")
    client.post(f"/api/verification/businesses/{leads[4]['id']}/manual",
                json={"decision": "NO_WEBSITE"})
    update_business(leads[5]["id"], website_status="UNCERTAIN")
    add_reminder(client, leads[0]["id"], utcnow() - hours(1))
    with get_session_factory()() as db:
        keep = add_business(db, "Дубль")
        dup = add_business(db, "Дубль")
    update_business(dup.id, is_deleted=True, merged_into_id=keep.id)

    body = report(client, tz_offset=offset)
    dashboard = client.get("/api/dashboard", params={"tz_offset": offset}).json()
    kpis = {kpi["key"]: kpi["value"] for kpi in dashboard["kpis"]}
    crm = dashboard["crm"]
    o = body["overview"]
    assert o["total"] == kpis["leads_total"] == crm["total"] == 7
    assert o["confirmed_no_website"] == kpis["confirmed_no_website"] == 1
    assert o["uncertain"] == kpis["needs_verification"] == 1
    for key in ("new", "in_work", "interested", "clients", "rejected", "do_not_contact"):
        assert o[key] == crm[key], key
    assert by_key(body["funnel"]["statuses"]) == {s["key"]: s["count"] for s in crm["statuses"]}
    assert body["activity"]["reminders_overdue"] == crm["overdue_reminders"] == 1
    assert o["with_contacts"] == 7 and o["without_contacts"] == 0
    assert body["funnel"]["in_work"] == 2  # CONTACTED + NEGOTIATION


def test_report_filters(client):
    cafe = category(client, "Кафе-звіт")
    salon = category(client, "Салон-звіт")
    a = create_lead(client, "А", city_name="Львів", region_name="Львівська", category_id=cafe,
                    phone="0671234567", priority="HIGH")
    b = create_lead(client, "Б", city_name="Дрогобич", region_name="Львівська", category_id=salon,
                    email="b@ukr.net")
    create_lead(client, "В", city_name="Київ", region_name="Київська", category_id=cafe)
    set_status(client, a["id"], "INTERESTED")
    set_status(client, b["id"], "CLIENT")
    update_business(b["id"], website_status="WEBSITE_NOT_FOUND")

    def total(**params):
        return report(client, **params)["overview"]["total"]

    assert total() == 3
    assert total(region="Львівська") == 2
    assert total(city="Київ") == 1
    assert total(region="Київська", city="Львів") == 0
    assert total(category_id=cafe) == 2
    assert total(crm_status="IN_WORK") == 1
    assert total(crm_status=["CLIENT", "NEW"]) == 2
    assert total(priority="HIGH") == 1
    assert total(website_status="WEBSITE_NOT_FOUND") == 1
    assert total(website_status="UNCHECKED") == 2
    assert total(contact="phone") == 1
    assert total(contact="none") == 1
    body = report(client, region="Львівська", category_id=cafe, crm_status="IN_WORK")
    assert body["overview"]["total"] == 1
    assert body["filters"][1:] == [
        {"label": "Область", "value": "Львівська"},
        {"label": "Категорія", "value": "Кафе-звіт"},
        {"label": "CRM-статус", "value": "У роботі"},
    ]
    for bad in ({"crm_status": "NOPE"}, {"priority": "MAX"}, {"website_status": "X"},
                {"contact": "fax"}, {"category_id": 0}, {"period": "year"},
                {"tz_offset": 99999}, {"period": "custom"},
                {"period": "custom", "date_from": "2026-02-01", "date_to": "2026-01-01"},
                {"period": "custom", "date_from": "not-a-date"}):
        response = client.get("/api/reports", params=bad)
        assert response.status_code == 422, bad
        assert error_code(response) == "validation_error"


def test_period_counts_leads_by_creation_date_with_local_days(client):
    ids = [create_lead(client, name)["id"] for name in ("до", "початок", "кінець", "після")]
    moments = [datetime(2026, 3, 9, 21, 59, tzinfo=UTC), datetime(2026, 3, 9, 22, 0, tzinfo=UTC),
               datetime(2026, 3, 10, 21, 59, tzinfo=UTC), datetime(2026, 3, 10, 22, 0, tzinfo=UTC)]
    for lead_id, moment in zip(ids, moments, strict=True):
        set_created(lead_id, moment)
    params = {"period": "custom", "date_from": "2026-03-10", "date_to": "2026-03-10",
              "tz_offset": -120}
    body = report(client, **params)
    assert body["overview"]["total"] == 2  # "початок" and "кінець": the local day in UTC+2
    assert body["period"]["start"].startswith("2026-03-09T22:00")
    assert body["timeline"]["bucket"] == "day"
    assert [(p["start"], p["leads_created"]) for p in body["timeline"]["points"]] == [
        ("2026-03-10", 2)]
    # the same day in UTC
    utc = report(client, **{**params, "tz_offset": 0})
    assert utc["overview"]["total"] == 2  # "кінець" (21:59) and "після" (22:00) are 10.03 UTC
    assert report(client)["overview"]["total"] == 4


def test_recent_presets_with_real_now(client):
    fresh = create_lead(client, "Сьогоднішній")
    week = create_lead(client, "Тиждень тому")
    old = create_lead(client, "Давній")
    set_created(week["id"], utcnow() - timedelta(days=5))
    set_created(old["id"], utcnow() - timedelta(days=100))
    offset = noon_offset()
    assert report(client, period="today", tz_offset=offset)["overview"]["total"] == 1
    assert report(client, period="7d", tz_offset=offset)["overview"]["total"] == 2
    assert report(client, period="30d", tz_offset=offset)["overview"]["total"] == 2
    assert report(client, period="90d", tz_offset=offset)["overview"]["total"] == 2
    assert report(client, period="all", tz_offset=offset)["overview"]["total"] == 3
    body = report(client, period="30d", tz_offset=offset)
    assert body["timeline"]["bucket"] == "day" and len(body["timeline"]["points"]) == 30
    assert sum(p["leads_created"] for p in body["timeline"]["points"]) == 2
    assert fresh["id"] != old["id"]


def test_activity_section(client):
    offset = noon_offset()
    lead = create_lead(client, "Активний")
    other = create_lead(client, "Інший")
    for kind in ("CALL", "CALL", "MESSAGE", "MEETING"):
        client.post(f"/api/crm/leads/{lead['id']}/interactions", json={"kind": kind, "text": "x"})
    long_ago = (utcnow() - timedelta(days=60)).isoformat()
    client.post(f"/api/crm/leads/{lead['id']}/interactions",
                json={"kind": "NOTE", "text": "давно", "occurred_at": long_ago})
    set_status(client, lead["id"], "CONTACTED")
    set_status(client, lead["id"], "INTERESTED")
    done = add_reminder(client, lead["id"], utcnow() + hours(2))
    client.patch(f"/api/crm/reminders/{done['id']}", json={"is_done": True})
    add_reminder(client, lead["id"], utcnow() - hours(2))
    add_reminder(client, other["id"], utcnow() + hours(5))
    set_status(client, other["id"], "DO_NOT_CONTACT")  # closes its open reminder

    week = report(client, period="7d", tz_offset=offset)["activity"]
    assert week["interactions_total"] == 4
    assert (week["calls"], week["messages"], week["meetings"], week["notes"]) == (2, 1, 1, 0)
    assert by_key(week["by_kind"])["CALL"] == 2
    assert week["status_changes"] == 3
    assert by_key(week["status_changes_to"]) == {**{s: 0 for s in by_key(
        week["status_changes_to"])}, "CONTACTED": 1, "INTERESTED": 1, "DO_NOT_CONTACT": 1}
    assert week["reminders_created"] == 3
    assert week["reminders_done"] == 1
    assert week["reminders_closed_dnc"] == 1
    assert (week["reminders_active"], week["reminders_overdue"]) == (1, 1)
    everything = report(client, tz_offset=offset)["activity"]
    assert everything["interactions_total"] == 5 and everything["notes"] == 1
    only_other = report(client, period="7d", tz_offset=offset, crm_status="DO_NOT_CONTACT")
    assert only_other["activity"]["interactions_total"] == 0
    assert only_other["activity"]["reminders_closed_dnc"] == 1


def test_website_section_separates_manual_and_automatic(client):
    leads = [create_lead(client, f"Сайт {i}")["id"] for i in range(6)]
    client.post(f"/api/verification/businesses/{leads[0]}/manual", json={"decision": "NO_WEBSITE"})
    client.post(f"/api/verification/businesses/{leads[1]}/manual",
                json={"decision": "HAS_WEBSITE", "url": "https://kava.com.ua"})
    update_business(leads[2], website_status="WEBSITE_FOUND", website_url="https://auto.com.ua")
    update_business(leads[3], website_status="WEBSITE_NOT_FOUND")
    update_business(leads[4], website_status="WEBSITE_BROKEN")
    w = report(client)["websites"]
    counts = by_key(w["items"])
    assert counts == {"found_manual": 1, "found_auto": 1, "no_website_manual": 1, "not_found": 1,
                      "uncertain": 0, "broken": 1, "unchecked": 1}
    assert (w["website_found"], w["manual_decisions"], w["checked"], w["unchecked"]) == (2, 2, 5, 1)
    assert sum(counts.values()) == w["total"] == 6


def test_contacts_section_ignores_deleted_contacts(client):
    a = create_lead(client, "Два контакти", phone="0671234567", email="a@ukr.net")
    b = create_lead(client, "Видалений", phone="0671234568")
    create_lead(client, "Порожній")
    phone_b = client.get(f"/api/crm/leads/{b['id']}/contacts").json()[0]
    assert client.delete(f"/api/crm/contacts/{phone_b['id']}").status_code == 204
    client.post(f"/api/crm/leads/{a['id']}/contacts",
                json={"type": "INSTAGRAM", "value": "https://instagram.com/kava_test"})
    c = report(client)["contacts"]
    assert (c["with_phone"], c["with_email"], c["with_social"], c["with_multiple"]) == (1, 1, 1, 1)
    assert (c["with_any"], c["without"], c["contacts_total"]) == (1, 2, 3)
    assert by_key(c["by_type"])["PHONE"] == 1


def test_geography_and_categories(client):
    cafe = category(client, "Кафе-гео")
    for i in range(3):
        create_lead(client, f"Л{i}", city_name="Львів", region_name="Львівська", category_id=cafe)
    create_lead(client, "К", city_name="Київ", region_name="Київська")
    create_lead(client, "Без міста")
    body = report(client)
    g = body["geography"]
    assert [(c["name"], c["region"], c["count"]) for c in g["cities"]] == [
        ("Львів", "Львівська", 3), ("Київ", "Київська", 1)]
    assert g["cities"][0]["top_categories"] == [{"name": "Кафе-гео", "count": 3}]
    assert g["unknown_city"] == 1 and g["cities_total"] == 2
    assert [(r["name"], r["count"], r["cities"]) for r in g["regions"]] == [
        ("Львівська", 3, 1), ("Київська", 1, 1), (None, 1, 0)]
    cats = body["categories"]
    assert [(c["name"], c["count"]) for c in cats["items"]] == [
        ("Кафе-гео", 3), ("Без категорії", 2)]
    assert cats["items"][0]["statuses"]["NEW"] == 3
    options = client.get("/api/reports/options").json()
    assert {c["name"]: c["count"] for c in options["cities"]} == {"Львів": 3, "Київ": 1}
    assert [r["name"] for r in options["regions"]] == ["Київська", "Львівська"]


def test_city_list_is_limited_but_totals_stay_exact(client):
    for index in range(25):
        insert_leads(1, prefix=f"Місто{index}", city=f"Місто {index:02d}", region="Область")
    g = report(client)["geography"]
    assert len(g["cities"]) == 20 and g["cities_total"] == 25
    assert g["other_cities_leads"] == 5
    wb = workbook(client.get("/api/reports/export", params={"sections": "geography"}))
    assert len(rows(wb["Міста"])) == 26  # the Excel file has every city


def test_report_export_file(client):
    lead = create_lead(client, '=HYPERLINK("x")', city_name="Львів", region_name="Львівська")
    set_status(client, lead["id"], "CLIENT")
    response = client.get("/api/reports/export", params={"tz_offset": -120})
    wb = workbook(response)
    assert wb.sheetnames == ["Загальне", "Воронка CRM", "Міста", "Області", "Категорії", "Сайти",
                             "Контакти", "Активність CRM", "Динаміка"]
    assert "prospect-report-" in response.headers["content-disposition"]
    overview = key_values(wb["Загальне"])
    assert overview["Усього лідів"] == 1 and overview["Клієнти"] == 1
    assert overview["Часовий пояс"] == "UTC+02:00"
    assert column(wb["Міста"], "Місто") == ["Львів"]
    for name, xml in sheet_xml(response).items():
        assert "<f>" not in xml, name

    one = client.get("/api/reports/export", params={"sections": ["funnel"]})
    assert workbook(one).sheetnames == ["Загальне", "Воронка CRM"]
    assert "prospect-report-funnel-" in one.headers["content-disposition"]
    bad = client.get("/api/reports/export", params={"sections": "secrets"})
    assert bad.status_code == 422 and error_code(bad) == "validation_error"
    period = client.get("/api/reports/export",
                        params={"period": "custom", "date_from": "2001-01-01",
                                "date_to": "2001-01-31"})
    assert key_values(workbook(period)["Загальне"])["Усього лідів"] == 0
    options = client.get("/api/reports/export/options").json()
    assert [s["key"] for s in options["sections"]][0] == "overview"


def test_report_does_not_count_interactions_of_merged_leads(client):
    lead = create_lead(client, "Живий")
    with get_session_factory()() as db:
        ghost = add_business(db, "Привид")
        db.add(Interaction(business_id=ghost.id, kind="CALL", text="x", occurred_at=utcnow()))
        db.commit()
    update_business(ghost.id, is_deleted=True, merged_into_id=lead["id"])
    body = report(client)
    assert body["overview"]["total"] == 1
    assert body["activity"]["interactions_total"] == 0


def test_reports_page(client):
    text = client.get("/reports").text
    for marker in ('id="rp-filters"', 'id="rp-report"', 'id="rp-export-report"',
                   'id="rp-export-leads"', 'data-export-section="geography"', 'id="crm-meta"',
                   "/static/js/reports.js", "/static/js/charts.js", "/static/js/export-dialog.js",
                   "/static/css/reports.css"):
        assert marker in text, marker
    assert "Етапі 8" not in text
    for asset in ("/static/js/reports.js", "/static/js/charts.js", "/static/css/reports.css",
                  "/static/css/export.css"):
        assert client.get(asset).status_code == 200, asset
