"""Reminders (next actions) and the agenda with the user's local day."""
from datetime import datetime, timedelta, timezone

import pytest

from app.database.session import get_session_factory
from app.models import Business
from app.models.mixins import utcnow
from app.services.crm.timeutil import day_bounds, server_tz_offset, to_utc
from tests.crm_data import (
    add_reminder,
    create_lead,
    error_code,
    hours,
    iso,
    noon_offset,
    set_status,
)

UTC = timezone.utc


@pytest.fixture()
def session(client):
    with get_session_factory()() as db:
        yield db


@pytest.mark.parametrize("now, offset, start, end", [
    # Kyiv in winter (UTC+2): 22:30 UTC is already 00:30 of the next local day.
    (datetime(2026, 3, 10, 22, 30, tzinfo=UTC), -120,
     datetime(2026, 3, 10, 22, 0, tzinfo=UTC), datetime(2026, 3, 11, 22, 0, tzinfo=UTC)),
    (datetime(2026, 3, 10, 21, 30, tzinfo=UTC), -120,
     datetime(2026, 3, 9, 22, 0, tzinfo=UTC), datetime(2026, 3, 10, 22, 0, tzinfo=UTC)),
    (datetime(2026, 3, 10, 12, 0, tzinfo=UTC), 0,
     datetime(2026, 3, 10, 0, 0, tzinfo=UTC), datetime(2026, 3, 11, 0, 0, tzinfo=UTC)),
    # UTC-5: 03:00 UTC is 22:00 of the previous local day.
    (datetime(2026, 3, 10, 3, 0, tzinfo=UTC), 300,
     datetime(2026, 3, 9, 5, 0, tzinfo=UTC), datetime(2026, 3, 10, 5, 0, tzinfo=UTC)),
])
def test_local_day_bounds(now, offset, start, end):
    assert day_bounds(now, offset) == (start, end)


def test_time_helpers():
    naive = datetime(2026, 3, 10, 12, 0)
    assert to_utc(naive).tzinfo == UTC
    assert to_utc(datetime(2026, 3, 10, 12, 0, tzinfo=timezone(timedelta(hours=2)))) == \
        datetime(2026, 3, 10, 10, 0, tzinfo=UTC)
    assert isinstance(server_tz_offset(), int)
    assert day_bounds(utcnow(), None)[1] - day_bounds(utcnow(), None)[0] == timedelta(days=1)


def test_reminder_lifecycle(client):
    lead = create_lead(client)
    due = utcnow() + hours(3)
    reminder = add_reminder(client, lead["id"], due, "Передзвонити після обіду")
    assert reminder["is_done"] is False and reminder["overdue"] is False

    row = client.get("/api/crm/leads", params={"q": "ранок"}).json()["items"][0]
    assert row["next_action"]["id"] == reminder["id"]
    assert row["open_reminders"] == 1

    later = utcnow() + hours(30)
    moved = client.patch(f"/api/crm/reminders/{reminder['id']}", json={"due_at": iso(later)}).json()
    assert moved["due_at"].startswith(iso(later)[:16])

    done = client.patch(f"/api/crm/reminders/{reminder['id']}", json={"is_done": True}).json()
    assert done["is_done"] is True and done["done_at"] is not None
    blocked = client.patch(f"/api/crm/reminders/{reminder['id']}",
                           json={"due_at": iso(utcnow() + hours(50))})
    assert blocked.status_code == 409  # a done reminder is reopened first

    reopened = client.patch(f"/api/crm/reminders/{reminder['id']}", json={"is_done": False}).json()
    assert reopened["is_done"] is False and reopened["done_at"] is None

    actions = [a["action"] for a in client.get(f"/api/crm/leads/{lead['id']}").json()["activity"]
               if a["entity_type"] == "reminder"]
    assert {"created", "rescheduled", "done", "reopened"} <= set(actions)

    assert client.delete(f"/api/crm/reminders/{reminder['id']}").status_code == 204
    assert client.get(f"/api/crm/leads/{lead['id']}/reminders").json() == []
    assert client.patch(f"/api/crm/reminders/{reminder['id']}",
                        json={"is_done": True}).status_code == 404


@pytest.mark.parametrize("body", [
    {"due_at": "2002-03-10T10:00:00Z", "text": "Рік з помилкою"},
    {"due_at": "завтра", "text": "Не дата"},
    {"text": "Без дати"},
    {"due_at": "2030-03-10T10:00:00Z", "text": "  "},
])
def test_reminder_validation(client, body):
    lead = create_lead(client)
    assert client.post(f"/api/crm/leads/{lead['id']}/reminders", json=body).status_code == 422


def test_do_not_contact_rules(client):
    lead = create_lead(client)
    reminder = add_reminder(client, lead["id"], utcnow() + hours(2))
    set_status(client, lead["id"], "DO_NOT_CONTACT")

    for body in ({"is_done": False}, {"due_at": iso(utcnow() + hours(5)), "is_done": False}):
        response = client.patch(f"/api/crm/reminders/{reminder['id']}", json=body)
        assert response.status_code == 409
        assert error_code(response) == "do_not_contact"
    # After the status changes again, planning works as usual.
    set_status(client, lead["id"], "TO_CONTACT")
    assert client.patch(f"/api/crm/reminders/{reminder['id']}",
                        json={"is_done": False}).status_code == 200


def test_agenda_scopes_use_the_local_day(client, session):
    offset = noon_offset()  # it is 12:00 for this "user" right now
    lead = create_lead(client, phone="+380671234567")
    other = create_lead(client, "Інший бізнес")
    now = utcnow()
    overdue = add_reminder(client, lead["id"], now - hours(2), "Прострочене")
    today = add_reminder(client, lead["id"], now + hours(3), "Сьогодні ввечері")
    tomorrow = add_reminder(client, other["id"], now + hours(14), "Завтра зранку")
    far = add_reminder(client, other["id"], now + timedelta(days=12), "За два тижні")
    finished = add_reminder(client, other["id"], now + hours(1), "Вже зроблено")
    client.patch(f"/api/crm/reminders/{finished['id']}", json={"is_done": True})

    def agenda(scope, **params):
        response = client.get("/api/crm/reminders",
                              params={"scope": scope, "tz_offset": offset, **params})
        assert response.status_code == 200, response.text
        return response.json()

    def ids(body):
        return [item["id"] for item in body["items"]]

    assert ids(agenda("overdue")) == [overdue["id"]]
    assert ids(agenda("today")) == [today["id"]]
    assert ids(agenda("upcoming")) == [tomorrow["id"]]
    assert ids(agenda("upcoming", days=14)) == [tomorrow["id"], far["id"]]
    assert ids(agenda("done")) == [finished["id"]]

    body = agenda("today")
    assert body["counts"] == {"overdue": 1, "today": 1, "upcoming": 1, "done": 1}
    item = body["items"][0]
    assert item["lead"]["name"] == "Кав'ярня «Ранок»"
    assert item["lead"]["main_contact"]["value"] == "+380671234567"
    assert agenda("overdue")["items"][0]["overdue"] is True

    # The lead list filter uses the same day.
    listed = client.get("/api/crm/leads", params={"action": "today", "tz_offset": offset}).json()
    assert [i["id"] for i in listed["items"]] == [lead["id"]]
    assert client.get("/api/crm/leads", params={"action": "overdue"}).json()["total"] == 1
    assert client.get("/api/crm/leads", params={"action": "none"}).json()["total"] == 0

    # Reminders of a merged business leave the agenda with it.
    row = session.get(Business, other["id"])
    row.is_deleted, row.merged_into_id = True, lead["id"]
    session.commit()
    assert agenda("upcoming", days=30)["items"] == []
    assert client.get("/api/crm/reminders", params={"scope": "later"}).status_code == 422
