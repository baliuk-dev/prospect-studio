"""Interaction history of a lead: calls, messages, replies, agreements, notes."""
from datetime import timedelta

import pytest

from app.models.mixins import utcnow
from tests.crm_data import create_lead, iso, set_status


def add(client, lead_id, kind="CALL", text="Подзвонив, просили перетелефонувати", **extra):
    return client.post(f"/api/crm/leads/{lead_id}/interactions",
                       json={"kind": kind, "text": text, **extra})


def test_add_edit_and_delete_interactions(client):
    lead = create_lead(client)
    earlier = utcnow() - timedelta(days=2)
    call = add(client, lead["id"], occurred_at=iso(earlier))
    assert call.status_code == 201
    message = add(client, lead["id"], "MESSAGE", "Надіслав приклад сайту в Telegram").json()

    listed = client.get(f"/api/crm/leads/{lead['id']}/interactions").json()
    assert [i["kind"] for i in listed] == ["CALL", "MESSAGE"]  # oldest first

    edited = client.patch(f"/api/crm/interactions/{message['id']}",
                          json={"kind": "CLIENT_REPLY", "text": "Відповіли: цікаво"}).json()
    assert edited["kind"] == "CLIENT_REPLY"
    assert edited["text"] == "Відповіли: цікаво"

    row = client.get("/api/crm/leads", params={"q": "ранок"}).json()["items"][0]
    assert row["last_interaction_kind"] == "CLIENT_REPLY"
    assert row["last_interaction_at"] is not None

    assert client.delete(f"/api/crm/interactions/{call.json()['id']}").status_code == 204
    assert len(client.get(f"/api/crm/leads/{lead['id']}/interactions").json()) == 1
    actions = [(a["entity_type"], a["action"]) for a in
               client.get(f"/api/crm/leads/{lead['id']}").json()["activity"]]
    assert ("interaction", "created") in actions
    assert ("interaction", "updated") in actions
    assert ("interaction", "deleted") in actions


@pytest.mark.parametrize("body", [
    {"kind": "CALL", "text": "   "},
    {"kind": "EMAIL", "text": "Лист"},
    {"kind": "CALL", "text": "x" * 5001},
])
def test_interaction_validation(client, body):
    lead = create_lead(client)
    assert client.post(f"/api/crm/leads/{lead['id']}/interactions", json=body).status_code == 422


def test_future_records_are_reminders_not_interactions(client):
    lead = create_lead(client)
    future = add(client, lead["id"], occurred_at=iso(utcnow() + timedelta(days=1)))
    assert future.status_code == 422
    assert "нагадування" in future.json()["error"]["message"]


def test_status_changes_keep_the_history(client):
    lead = create_lead(client, note="Перша нотатка")
    add(client, lead["id"], "AGREEMENT", "Домовились про зустріч у п'ятницю")
    for status in ("CONTACTED", "REJECTED", "DO_NOT_CONTACT"):
        set_status(client, lead["id"], status)
    client.patch(f"/api/crm/leads/{lead['id']}", json={"name": "Нова назва"})

    kinds = [i["kind"] for i in client.get(f"/api/crm/leads/{lead['id']}/interactions").json()]
    assert kinds == ["NOTE", "AGREEMENT"]
    # A "do not contact" lead still accepts records (e.g. the reason for it).
    assert add(client, lead["id"], "NOTE", "Просили більше не дзвонити").status_code == 201


def test_interaction_filters(client):
    fresh = create_lead(client, "Без взаємодій")
    recent = create_lead(client, "Нещодавно")
    old = create_lead(client, "Давно")
    add(client, recent["id"])
    add(client, old["id"], occurred_at=iso(utcnow() - timedelta(days=45)))

    def ids(value):
        body = client.get("/api/crm/leads", params={"interaction": value}).json()
        return sorted(item["id"] for item in body["items"])

    assert ids("none") == [fresh["id"]]
    assert ids("any") == sorted([recent["id"], old["id"]])
    assert ids("recent") == [recent["id"]]
    assert ids("stale") == [old["id"]]
    by_last = client.get("/api/crm/leads", params={"sort": "last_interaction",
                                                   "direction": "desc"}).json()
    assert by_last["items"][0]["id"] == recent["id"]
