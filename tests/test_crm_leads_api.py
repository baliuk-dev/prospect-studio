"""Leads Database API: manual creation, list (search, filters, sorting, pages), CRM
status and priority with history and stale-value protection, bulk actions."""
import pytest
from sqlalchemy import select

from app.database.session import get_session_factory
from app.models import ActivityLog, Business, BusinessSource
from app.models.mixins import utcnow
from tests.crm_data import add_reminder, create_lead, error_code, hours, set_status
from tests.verification_jobs_data import add_business


@pytest.fixture()
def session(client):
    with get_session_factory()() as db:
        yield db


def names(body: dict) -> list[str]:
    return [item["name"] for item in body["items"]]


def test_create_lead_by_hand(client, session):
    lead = create_lead(client, city_name="Львів", phone="067 111 22 33",
                       email="Info@Ranok.UA", priority="HIGH", note="Знайомий власника")

    assert lead["crm_status"] == "NEW"
    assert lead["priority"] == "HIGH"
    assert lead["city_name"] == "Львів"
    contacts = {c["type"]: c for c in lead["contacts"]}
    assert contacts["PHONE"]["value"] == "+380671112233"
    assert contacts["PHONE"]["is_primary"] is True
    assert contacts["PHONE"]["source"] == "manual"
    assert contacts["EMAIL"]["value"] == "info@ranok.ua"
    assert lead["main_contact"]["type"] == "PHONE"
    assert [s["source"] for s in lead["sources"]] == ["manual"]
    assert [(i["kind"], i["text"]) for i in lead["interactions"]] == [("NOTE", "Знайомий власника")]
    assert lead["website_status"] is None  # not checked yet: CRM does not guess it
    assert any(a["action"] == "created" for a in lead["activity"])

    business = session.get(Business, lead["id"])
    assert business.name_normalized == "кавярня ранок"
    source = session.scalar(select(BusinessSource).where(BusinessSource.business_id == lead["id"]))
    assert source.source == "manual"


def test_create_warns_about_similar_businesses(client):
    first = create_lead(client, city_name="Львів", phone="+380671112233")

    same_name = client.post("/api/crm/leads", json={"name": "КАВ'ЯРНЯ РАНОК", "city_name": "Львів"})
    assert same_name.status_code == 409
    assert error_code(same_name) == "possible_duplicate"
    assert same_name.json()["error"]["details"]["duplicates"][0]["id"] == first["id"]

    same_phone = client.post("/api/crm/leads",
                             json={"name": "Інша назва", "phone": "067-111-22-33"})
    assert same_phone.status_code == 409

    # Another city with the same name is not a duplicate; force creates anyway.
    other_city = client.post("/api/crm/leads", json={"name": "Кав'ярня Ранок", "city_name": "Київ"})
    assert other_city.status_code == 201
    forced = client.post("/api/crm/leads", json={"name": "Кав'ярня Ранок", "city_name": "Львів",
                                                 "force": True})
    assert forced.status_code == 201


@pytest.mark.parametrize("body", [
    {"name": "   "},
    {"name": "!!!"},
    {"name": "Кава", "category_id": 999999},
    {"name": "Кава", "phone": "12"},
    {"name": "Кава", "email": "not-an-email"},
    {"name": "Кава", "website_url": "javascript:alert(1)"},
    {"name": "Кава", "crm_status": "VERIFIED"},
    {"name": "Кава", "priority": "TOP"},
])
def test_create_validates_input(client, body):
    assert client.post("/api/crm/leads", json=body).status_code == 422


def test_list_search_filters_and_counts(client, session):
    create_lead(client, city_name="Львів", phone="+380671112233", email="hello@ranok.ua")
    shina = create_lead(client, "Шиномонтаж Колесо", city_name="Київ", phone="+380509998877",
                        priority="URGENT")
    salon = create_lead(client, "Salon Bella", city_name="Київ")
    checked = add_business(session, "Пекарня Хліб", status="WEBSITE_NOT_FOUND", city="Київ")
    set_status(client, shina["id"], "CONTACTED")
    set_status(client, salon["id"], "CLIENT")

    def get(**params):
        response = client.get("/api/crm/leads", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    assert get()["total"] == 4
    assert names(get(q="ранок")) == ["Кав'ярня «Ранок»"]          # Cyrillic, any case
    assert names(get(q="КОЛЕСО")) == ["Шиномонтаж Колесо"]
    assert names(get(q="bella")) == ["Salon Bella"]
    assert names(get(q="777 66 55")) == []                        # unknown number
    assert names(get(q="999 88 77")) == ["Шиномонтаж Колесо"]     # phone in any format
    assert names(get(q="ranok.ua")) == ["Кав'ярня «Ранок»"]       # e-mail
    assert names(get(q="100%_")) == []                            # LIKE wildcards are literal

    assert names(get(crm_status="CONTACTED")) == ["Шиномонтаж Колесо"]
    assert sorted(names(get(crm_status="IN_WORK"))) == ["Шиномонтаж Колесо"]
    assert sorted(names(get(crm_status=["NEW", "CLIENT"]))) == sorted(
        ["Кав'ярня «Ранок»", "Salon Bella", "Пекарня Хліб"])
    assert names(get(priority="URGENT")) == ["Шиномонтаж Колесо"]
    assert names(get(website_status="WEBSITE_NOT_FOUND")) == ["Пекарня Хліб"]
    assert len(get(website_status="UNCHECKED")["items"]) == 3
    expected = ["Шиномонтаж Колесо", "Salon Bella", "Пекарня Хліб"]
    assert sorted(names(get(city="Київ"))) == sorted(expected)
    assert names(get(contact="email")) == ["Кав'ярня «Ранок»"]
    assert names(get(contact="none")) == ["Salon Bella"]

    # Funnel counts use every filter except the status itself.
    counts = get(city="Київ", crm_status="CLIENT")["status_counts"]
    assert counts["NEW"] == 1 and counts["CONTACTED"] == 1 and counts["CLIENT"] == 1
    assert counts["DO_NOT_CONTACT"] == 0

    ids = client.get("/api/crm/leads/ids", params={"city": "Київ"}).json()
    assert sorted(ids["ids"]) == sorted([shina["id"], salon["id"], checked.id])
    assert ids["truncated"] is False
    assert client.get("/api/crm/cities").json() == ["Київ", "Львів"]

    assert client.get("/api/crm/leads", params={"crm_status": "VERIFIED"}).status_code == 422
    # "score" became a valid sort in stage 11.1; an unknown key is still refused
    assert client.get("/api/crm/leads", params={"sort": "popularity"}).status_code == 422


def test_list_sorting_and_pages(client):
    for index, priority in enumerate(["LOW", "URGENT", "MEDIUM", "HIGH", "MEDIUM"]):
        create_lead(client, f"Бізнес {index}", priority=priority)

    body = client.get("/api/crm/leads", params={"sort": "priority", "direction": "desc"}).json()
    priorities = [item["priority"] for item in body["items"]]
    assert priorities == ["URGENT", "HIGH", "MEDIUM", "MEDIUM", "LOW"]

    by_name = client.get("/api/crm/leads", params={"sort": "name", "direction": "asc"}).json()
    assert names(by_name) == [f"Бізнес {i}" for i in range(5)]

    page = client.get("/api/crm/leads", params={"sort": "name", "direction": "asc",
                                                "limit": 2, "offset": 2}).json()
    assert page["total"] == 5 and page["limit"] == 2 and page["offset"] == 2
    assert names(page) == ["Бізнес 2", "Бізнес 3"]


def test_status_change_is_logged_and_protected_from_stale_values(client):
    lead = create_lead(client)

    response = client.patch(f"/api/crm/leads/{lead['id']}",
                            json={"crm_status": "CONTACTED", "expected_crm_status": "NEW"})
    assert response.status_code == 200
    body = response.json()
    assert body["crm_status"] == "CONTACTED"
    assert body["previous_status"] == "NEW"
    assert body["status_changed_at"] is not None

    # Another tab still shows NEW: its change must not overwrite CONTACTED silently.
    stale = client.patch(f"/api/crm/leads/{lead['id']}",
                         json={"crm_status": "REJECTED", "expected_crm_status": "NEW"})
    assert stale.status_code == 409
    assert error_code(stale) == "stale_value"
    assert client.get(f"/api/crm/leads/{lead['id']}").json()["crm_status"] == "CONTACTED"

    set_status(client, lead["id"], "INTERESTED")
    history = client.get(f"/api/crm/leads/{lead['id']}/history",
                         params={"field": "crm_status"}).json()
    assert [(h["old_value"], h["new_value"]) for h in history] == [
        ("CONTACTED", "INTERESTED"), ("NEW", "CONTACTED")]
    assert all(h["actor"] == "user" for h in history)
    assert "Зацікавлений" in history[0]["summary"] or "INTERESTED" not in history[0]["summary"]

    # The same value again changes nothing and logs nothing.
    set_status(client, lead["id"], "INTERESTED")
    assert len(client.get(f"/api/crm/leads/{lead['id']}/history",
                          params={"field": "crm_status"}).json()) == 2


def test_priority_and_business_fields(client, session):
    lead = create_lead(client)

    body = client.patch(f"/api/crm/leads/{lead['id']}",
                        json={"priority": "URGENT", "expected_priority": "MEDIUM",
                              "name": "Кав'ярня Світанок", "city_name": " Львів ",
                              "address": "пл. Ринок, 1"}).json()
    assert body["priority"] == "URGENT"
    assert body["name"] == "Кав'ярня Світанок"
    assert body["city_name"] == "Львів"
    assert session.get(Business, lead["id"]).name_normalized == "кавярня світанок"
    found = client.get("/api/crm/leads", params={"q": "світанок"}).json()
    assert names(found) == ["Кав'ярня Світанок"]

    stale = client.patch(f"/api/crm/leads/{lead['id']}",
                         json={"priority": "LOW", "expected_priority": "MEDIUM"})
    assert stale.status_code == 409
    assert client.patch(f"/api/crm/leads/{lead['id']}", json={"name": "  "}).status_code == 422

    fields = [row.field for row in session.scalars(
        select(ActivityLog).where(ActivityLog.business_id == lead["id"]))]
    assert "priority" in fields and "name" in fields


def test_crm_status_never_touches_the_website_status(client, session):
    business = add_business(session, "Пекарня Хліб", status="MANUAL_CONFIRMED_NO_WEBSITE")

    set_status(client, business.id, "CONTACTED")
    client.post("/api/crm/leads/bulk/status", json={"business_ids": [business.id],
                                                     "crm_status": "INTERESTED"})

    session.expire_all()
    stored = session.get(Business, business.id)
    assert stored.crm_status == "INTERESTED"
    assert stored.website_status == "MANUAL_CONFIRMED_NO_WEBSITE"
    detail = client.get(f"/api/verification/businesses/{business.id}").json()
    assert detail["website_status"] == "MANUAL_CONFIRMED_NO_WEBSITE"


def test_bulk_actions_skip_do_not_contact(client, session):
    first = create_lead(client, "Перший")
    second = create_lead(client, "Другий")
    blocked = create_lead(client, "Не дзвонити")
    set_status(client, blocked["id"], "DO_NOT_CONTACT")
    set_status(client, second["id"], "TO_CONTACT")
    ids = [first["id"], second["id"], blocked["id"], 999999]

    status = client.post("/api/crm/leads/bulk/status",
                         json={"business_ids": ids, "crm_status": "TO_CONTACT"}).json()
    assert status == {"requested": 4, "updated": 1, "unchanged": 1, "skipped_dnc": 1,
                      "not_found": 1}

    priority = client.post("/api/crm/leads/bulk/priority",
                           json={"business_ids": ids, "priority": "HIGH"}).json()
    assert (priority["updated"], priority["skipped_dnc"]) == (2, 1)

    due = utcnow() + hours(30)
    reminder = client.post("/api/crm/leads/bulk/reminder", json={
        "business_ids": ids, "due_at": due.isoformat(), "text": "Надіслати пропозицію"}).json()
    assert (reminder["updated"], reminder["skipped_dnc"], reminder["not_found"]) == (2, 1, 1)

    blocked_now = client.get(f"/api/crm/leads/{blocked['id']}").json()
    assert blocked_now["crm_status"] == "DO_NOT_CONTACT"
    assert blocked_now["priority"] == "MEDIUM"
    assert blocked_now["reminders"] == []
    assert client.get(f"/api/crm/leads/{first['id']}").json()["open_reminders"] == 1

    assert client.post("/api/crm/leads/bulk/status",
                       json={"business_ids": [], "crm_status": "NEW"}).status_code == 422


def test_do_not_contact_closes_open_reminders(client):
    lead = create_lead(client)
    add_reminder(client, lead["id"], utcnow() + hours(5))

    body = set_status(client, lead["id"], "DO_NOT_CONTACT")
    assert body["open_reminders"] == 0
    assert body["next_action"] is None
    assert all(r["is_done"] for r in body["reminders"])
    assert any(a["action"] == "closed_dnc" for a in body["activity"])

    refused = client.post(f"/api/crm/leads/{lead['id']}/reminders",
                          json={"due_at": (utcnow() + hours(5)).isoformat(), "text": "Ще раз"})
    assert refused.status_code == 409
    assert error_code(refused) == "do_not_contact"


def test_merged_and_deleted_businesses_are_not_leads(client, session):
    keep = add_business(session, "Кава на розі")
    merged = add_business(session, "Кава на розі ", phone=None)
    gone = add_business(session, "Закрито", phone=None)
    merged_row = session.get(Business, merged.id)
    merged_row.is_deleted, merged_row.merged_into_id = True, keep.id
    session.get(Business, gone.id).is_deleted = True
    session.commit()

    body = client.get("/api/crm/leads").json()
    assert [item["id"] for item in body["items"]] == [keep.id]
    response = client.get(f"/api/crm/leads/{merged.id}")
    assert response.status_code == 404
    response = client.patch(f"/api/crm/leads/{gone.id}", json={"crm_status": "CLIENT"})
    assert response.status_code == 404
    bulk = client.post("/api/crm/leads/bulk/status",
                       json={"business_ids": [merged.id], "crm_status": "CLIENT"}).json()
    assert bulk["not_found"] == 1
