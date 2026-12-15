"""Stage 11.6: sales analytics — the funnel from search to a client, contact channels, the
deal forecast with currencies and the monthly goals."""
from datetime import date, datetime, timezone

from sqlalchemy import text

from app.database.session import get_session_factory
from app.services.analytics import months
from app.services.sales.common import local_today
from tests.crm_data import create_lead
from tests.demo_data import create_demo

ITEM = {"name": "Сайт", "quantity_milli": 1000, "unit_price_minor": 1000000}


def sql(statement: str, **params) -> None:
    with get_session_factory()() as db:
        db.execute(text(statement), params)
        db.commit()


def talk(client, lead_id, kind, channel, direction, outcome=None):
    response = client.post(f"/api/crm/leads/{lead_id}/interactions", json={
        "kind": kind, "text": "Запис", "channel": channel, "direction": direction,
        "outcome": outcome})
    assert response.status_code == 201, response.text


def analytics(client, **params) -> dict:
    query = {"period": "all", "tz_offset": 0, **params}
    response = client.get("/api/analytics", params=query)
    assert response.status_code == 200, response.text
    return response.json()


def build(client) -> dict:
    """A: no website, contacted twice, replied, demo viewed, proposal sent, deal won.
    B: website found, one call with interest, an open USD deal. C: only found (Lviv)."""
    a = create_lead(client, "Кава А", phone="050 111 22 33")["id"]
    b = create_lead(client, "Квіти Б", phone="050 111 22 44")["id"]
    c = create_lead(client, "Шини В", city_name="Львів")["id"]
    now = datetime.now(timezone.utc).isoformat()
    sql("UPDATE businesses SET website_status = 'WEBSITE_NOT_FOUND', website_checked_at = :now "
        "WHERE id = :id", now=now, id=a)
    sql("UPDATE businesses SET website_status = 'WEBSITE_FOUND', website_checked_at = :now "
        "WHERE id = :id", now=now, id=b)
    talk(client, a, "CALL", "PHONE", "OUTBOUND", "NO_ANSWER")
    talk(client, a, "MESSAGE", "VIBER", "OUTBOUND", "SENT")
    talk(client, a, "CLIENT_REPLY", "VIBER", "INBOUND", "REPLIED")
    client.post(f"/api/crm/leads/{a}/interactions", json={"kind": "NOTE", "text": "Нотатка"})
    talk(client, b, "CALL", "PHONE", "OUTBOUND", "INTERESTED")
    demo = create_demo(client, a)
    assert client.post(f"/api/demo-studio/demos/{demo['id']}/publication").status_code == 200
    sql("UPDATE demo_publications SET views_count = 3")
    created = client.post("/api/proposals", json={"business_id": a}).json()
    item = client.patch(f"/api/proposals/{created['id']}",
                        json={"revision": created["revision"], "items": [ITEM]}).json()
    assert client.post(f"/api/proposals/{item['id']}/status",
                       json={"status": "SENT"}).status_code == 200
    assert item["deal"]  # the proposal opened a deal; the client takes it
    won = client.patch(f"/api/deals/{item['deal']['id']}", json={"stage": "WON"})
    assert won.status_code == 200 and won.json()["amount_minor"] == 1000000, won.text
    next_month = months.shift(local_today(), 1).isoformat()
    open_deal = client.post("/api/deals", json={
        "business_id": b, "amount_minor": 50000, "currency": "USD",
        "expected_close_on": next_month})
    assert open_deal.status_code == 201, open_deal.text
    return {"a": a, "b": b, "c": c, "next_month": next_month}


def test_funnel_channels_and_period(client):
    build(client)
    data = analytics(client)
    funnel = {step["key"]: step for step in data["funnel"]}
    assert [step["key"] for step in data["funnel"]] == [
        "found", "checked", "no_website", "contacted", "replied", "demo", "demo_viewed",
        "proposal_sent", "client"]
    assert {key: step["count"] for key, step in funnel.items()} == {
        "found": 3, "checked": 2, "no_website": 1, "contacted": 2, "replied": 2, "demo": 1,
        "demo_viewed": 1, "proposal_sent": 1, "client": 1}
    assert funnel["found"]["share"] == 1.0 and funnel["found"]["conversion"] is None
    assert funnel["checked"]["conversion"] == round(2 / 3, 4)
    assert funnel["contacted"]["conversion"] == 2.0  # counted on its own, shown as it is
    channels = {row["key"]: row for row in data["channels"]}
    assert list(channels) == ["PHONE", "VIBER"]  # notes are not contacts
    assert channels["PHONE"] | {"label": None} == {
        "key": "PHONE", "label": None, "interactions": 2, "outbound": 2, "inbound": 0,
        "leads": 2, "replied_leads": 1, "positive": 1, "response_rate": 0.5}
    assert channels["VIBER"]["inbound"] == 1 and channels["VIBER"]["response_rate"] == 1.0
    outcomes = {row["key"]: row["count"] for row in data["outcomes"]}
    assert outcomes == {"NO_ANSWER": 1, "SENT": 1, "REPLIED": 1, "INTERESTED": 1}

    lviv = analytics(client, city="Львів")
    assert [step["count"] for step in lviv["funnel"]][:2] == [1, 0]
    assert lviv["channels"] == [] and lviv["forecast"]["open_deals"] == 0
    assert {"label": "Місто", "value": "Львів"} in lviv["filters"]
    past = analytics(client, period="custom", date_from="2000-01-01", date_to="2000-01-31")
    assert past["funnel"][0]["count"] == 0 and past["channels"] == []
    assert past["forecast"]["won"] == 0 and past["forecast"]["win_rate"] is None
    assert past["forecast"]["open_deals"] == 1  # open deals are "now", not in the period
    assert analytics(client, period="7d")["funnel"][0]["count"] == 3
    bad = client.get("/api/analytics", params={"period": "custom"})
    assert bad.status_code == 422


def test_forecast_currencies_and_goals(client):
    ids = build(client)
    forecast = analytics(client)["forecast"]
    assert forecast["currency"] == "UAH" and forecast["missing_rates"] == ["USD"]
    assert forecast["open_deals"] == 1
    assert forecast["open_amount"] == {"currency": "UAH", "amount_minor": 0,
                                       "other": {"USD": 50000}}
    month = {row["key"]: row for row in forecast["months"]}[ids["next_month"][:7]]
    assert month["deals"] == 1 and month["weighted"]["other"] == {"USD": 5000}  # 10 %
    assert forecast["won"] == 1 and forecast["lost"] == 0 and forecast["win_rate"] == 1.0
    assert forecast["won_amount"]["amount_minor"] == 1000000
    assert forecast["average_won"]["amount_minor"] == 1000000
    assert 0 <= forecast["average_cycle_days"] < 1
    assert forecast["won_months"][-1]["deals"] == 1 and len(forecast["won_months"]) == 6

    assert client.put("/api/sales/settings", json={"rates": {"USD": "40"}}).status_code == 200
    converted = analytics(client)["forecast"]
    assert converted["missing_rates"] == []
    assert converted["open_amount"] == {"currency": "UAH", "amount_minor": 2000000, "other": {}}
    assert converted["open_weighted"]["amount_minor"] == 200000

    assert client.get("/api/analytics/goals").json() == {
        "contacts": None, "demos": None, "proposals": None, "clients": None, "revenue": None}
    assert client.put("/api/analytics/goals", json={"contacts": -1}).status_code == 422
    saved = client.put("/api/analytics/goals", json={"contacts": 4, "revenue": 20000})
    assert saved.status_code == 200 and saved.json()["revenue"] == 20000
    goals = analytics(client, city="Львів")["goals"]  # the goals ignore the page filters
    items = {item["key"]: item for item in goals["items"]}
    assert items["contacts"]["actual"] == 2 and items["contacts"]["share"] == 0.5
    assert items["demos"]["actual"] == 1 and items["demos"]["target"] is None
    assert items["proposals"]["actual"] == 1 and items["clients"]["actual"] == 1
    assert items["revenue"]["target"] == 2000000 and items["revenue"]["actual"] == 1000000
    assert items["revenue"]["share"] == 0.5
    assert 1 <= goals["days_passed"] <= goals["days_total"] <= 31
    assert items["contacts"]["expected"] == round(4 * goals["days_passed"]
                                                  / goals["days_total"], 2)


def test_deleted_leads_are_not_counted(client):
    ids = build(client)
    sql("UPDATE businesses SET is_deleted = 1 WHERE id = :id", id=ids["a"])  # merged away
    data = analytics(client)
    assert data["funnel"][0]["count"] == 2
    assert {row["key"] for row in data["channels"]} == {"PHONE"}
    assert data["forecast"]["won"] == 0
    items = {item["key"]: item["actual"] for item in data["goals"]["items"]}
    assert items["clients"] == 0 and items["demos"] == 0


def test_months_helper():
    assert months.shift(date(2026, 11, 15), 3) == date(2027, 2, 1)
    assert months.shift(date(2026, 1, 1), -1) == date(2025, 12, 1)
    assert months.label(date(2026, 11, 1)) == "листопад 2026"
    start, end = months.bounds(date(2026, 3, 1), -120)  # UTC+2: local midnight is 22:00 UTC
    assert start == datetime(2026, 2, 28, 22, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 3, 31, 22, 0, tzinfo=timezone.utc)
    late = datetime(2026, 3, 31, 22, 30, tzinfo=timezone.utc)
    assert months.local_month(late, -120) == date(2026, 4, 1)


def test_analytics_page(client):
    page = client.get("/reports/analytics")
    assert page.status_code == 200
    assert 'id="an-report"' in page.text and "/static/js/analytics.js" in page.text
    assert 'href="/reports/analytics" aria-current="true"' in page.text
    reports = client.get("/reports")
    assert reports.status_code == 200 and 'href="/reports" aria-current="true"' in reports.text
