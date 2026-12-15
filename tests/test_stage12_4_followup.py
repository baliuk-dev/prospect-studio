"""Stage 12.4 (2.2.0): «Позначити надісланою» — the proposal becomes SENT, the sending is
recorded in the lead's history and a follow-up reminder is planned (+3 / +7 days / none)
unless an open reminder for the next 7 days already exists. Nothing is ever sent by the
program. No network anywhere."""
from datetime import datetime, timedelta

import pytest

from app.models.mixins import utcnow
from tests.crm_data import add_reminder, create_lead, error_code, noon_offset, set_status
from tests.demo_data import create_business
from tests.test_stage11_5_sales import ITEM, patch, proposal, status


def ready(client, name="Студія Тест"):
    lead = create_business(client, name, phone="+380671234567")
    item = patch(client, proposal(client, lead["id"]), items=[ITEM])
    return lead, item


def preview(client, item, **params) -> dict:
    response = client.get(f"/api/proposals/{item['id']}/send-preview", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def history(client, lead_id) -> list[dict]:
    return client.get(f"/api/crm/leads/{lead_id}/interactions").json()


def reminders(client, lead_id) -> list[dict]:
    return client.get(f"/api/crm/leads/{lead_id}/reminders").json()


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_preview_offers_three_days_and_the_lead_channels(client):
    lead, item = ready(client)
    body = preview(client, item, tz_offset=noon_offset())
    assert body["can_send"] is True and body["blocked_reason"] is None
    assert body["follow_up_options"] == [3, 7] and body["default_follow_up"] == 3
    assert body["window_days"] == 7 and body["existing_reminder"] is None
    assert body["number"] == item["number"] and body["status"] == "DRAFT"
    assert "VIBER" in body["channels"] and "PHONE" not in body["channels"]
    # the preview changes nothing
    assert client.get(f"/api/proposals/{item['id']}").json()["status"] == "DRAFT"
    assert history(client, lead["id"]) == [] and reminders(client, lead["id"]) == []


def test_preview_blocks_what_cannot_be_sent(client):
    lead = create_lead(client, "Порожня")
    empty = proposal(client, lead["id"])
    body = preview(client, empty)
    assert body["can_send"] is False and "позицію" in body["blocked_reason"]
    other, item = ready(client, "Не турбувати")
    set_status(client, other["id"], "DO_NOT_CONTACT")
    body = preview(client, item)
    assert body["can_send"] is False and "не контактувати" in body["blocked_reason"]
    assert client.get("/api/proposals/999/send-preview").status_code == 404


@pytest.mark.parametrize("days", [3, 7])
def test_mark_sent_records_the_sending_and_plans_a_reminder(client, days):
    lead, item = ready(client)
    offset = noon_offset()
    now = utcnow()
    response = status(client, item, "SENT", record_interaction=True, follow_up_days=days,
                      channel="VIBER", tz_offset=offset)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "SENT"
    follow = body["follow_up"]
    assert follow["interaction_id"] and follow["reminder_existing"] is False
    reminder = follow["reminder"]
    assert reminder["business_id"] == lead["id"]
    assert reminder["text"] == f"Нагадати про {item['number']}: чи переглянув клієнт пропозицію"
    # local time is 12:00 now: the reminder is at 10:00 local, `days` days later
    expected = now.replace(tzinfo=parse(reminder["due_at"]).tzinfo) + timedelta(days=days,
                                                                                hours=-2)
    assert abs(parse(reminder["due_at"]) - expected) < timedelta(minutes=3)
    [interaction] = history(client, lead["id"])
    assert interaction["id"] == follow["interaction_id"]
    assert interaction["direction"] == "OUTBOUND" and interaction["outcome"] == "SENT"
    assert interaction["channel"] == "VIBER"
    assert item["number"] in interaction["text"] and interaction["text"].startswith("Viber: ")
    assert [r["id"] for r in reminders(client, lead["id"])] == [reminder["id"]]
    activity = client.get(f"/api/crm/leads/{lead['id']}/history").json()
    summaries = [a["summary"] for a in activity]
    assert any(item["number"] in s and "заплановано нагадування" in s for s in summaries)
    linked = next(a for a in activity if a["action"] == "follow_up")
    assert linked["entity_type"] == "proposal" and linked["entity_id"] == item["id"]


def test_existing_reminder_within_seven_days_is_kept(client):
    lead, item = ready(client)
    existing = add_reminder(client, lead["id"], utcnow() + timedelta(days=5), "Передзвонити")
    shown = preview(client, item)
    assert shown["existing_reminder"]["id"] == existing["id"]
    assert shown["default_follow_up"] is None
    response = status(client, item, "SENT", record_interaction=True, follow_up_days=3)
    assert response.status_code == 200, response.text
    follow = response.json()["follow_up"]
    assert follow["reminder_existing"] is True and follow["reminder"]["id"] == existing["id"]
    assert [r["id"] for r in reminders(client, lead["id"])] == [existing["id"]]
    summaries = [a["summary"] for a in client.get(f"/api/crm/leads/{lead['id']}/history").json()]
    assert any("нагадування вже було заплановано" in s for s in summaries)


def test_later_or_done_reminders_do_not_block_a_new_one(client):
    lead, item = ready(client)
    later = add_reminder(client, lead["id"], utcnow() + timedelta(days=10), "Пізніше")
    done = add_reminder(client, lead["id"], utcnow() + timedelta(days=2), "Зроблене")
    assert client.patch(f"/api/crm/reminders/{done['id']}",
                        json={"is_done": True}).status_code == 200
    assert preview(client, item)["existing_reminder"] is None
    follow = status(client, item, "SENT", follow_up_days=7).json()["follow_up"]
    assert follow["reminder_existing"] is False and follow["interaction_id"] is None
    ids = {r["id"] for r in reminders(client, lead["id"])}
    assert {later["id"], done["id"], follow["reminder"]["id"]} <= ids


def test_without_a_reminder_only_the_sending_is_recorded(client):
    lead, item = ready(client)
    response = status(client, item, "SENT", record_interaction=True, follow_up_days=None)
    assert response.status_code == 200, response.text
    follow = response.json()["follow_up"]
    assert follow["reminder"] is None and follow["interaction_id"]
    assert reminders(client, lead["id"]) == []
    [interaction] = history(client, lead["id"])
    assert interaction["channel"] is None and interaction["kind"] == "MESSAGE"


def test_plain_status_change_works_as_before(client):
    lead, item = ready(client)
    response = status(client, item, "SENT")
    assert response.status_code == 200, response.text
    assert response.json().get("follow_up") is None
    assert history(client, lead["id"]) == [] and reminders(client, lead["id"]) == []


def test_bad_follow_up_values_are_rejected_and_change_nothing(client):
    lead, item = ready(client)
    for body in ({"follow_up_days": 5}, {"channel": "PIGEON"}, {"follow_up_days": 0}):
        response = status(client, item, "SENT", record_interaction=True, **body)
        assert response.status_code == 422, body
    assert client.get(f"/api/proposals/{item['id']}").json()["status"] == "DRAFT"
    assert history(client, lead["id"]) == [] and reminders(client, lead["id"]) == []


def test_refused_send_records_nothing(client):
    lead, item = ready(client)
    set_status(client, lead["id"], "DO_NOT_CONTACT")
    response = status(client, item, "SENT", record_interaction=True, follow_up_days=3)
    assert response.status_code == 409 and error_code(response) == "do_not_contact"
    assert history(client, lead["id"]) == [] and reminders(client, lead["id"]) == []


def test_nothing_is_sent_by_the_program(client):
    from sqlalchemy import func, select

    from app.database.session import get_session_factory
    from app.models import Job

    lead, item = ready(client)
    with get_session_factory()() as db:
        jobs = db.scalar(select(func.count(Job.id)))
    response = status(client, item, "SENT", record_interaction=True, follow_up_days=3,
                      channel="EMAIL")
    assert response.status_code == 200, response.text
    with get_session_factory()() as db:
        assert db.scalar(select(func.count(Job.id))) == jobs  # no background sending job
    [interaction] = history(client, lead["id"])
    # recorded as done by the person (outcome «Надіслано»), not queued for sending
    assert interaction["outcome"] == "SENT" and interaction["channel"] == "EMAIL"
