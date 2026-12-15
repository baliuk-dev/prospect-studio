"""Shared helpers for the CRM (stage 7) tests. No network is used anywhere."""
from datetime import datetime, timedelta, timezone

from app.models.mixins import utcnow


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def create_lead(client, name="Кав'ярня «Ранок»", **fields) -> dict:
    response = client.post("/api/crm/leads", json={"name": name, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def set_status(client, lead_id: int, status: str) -> dict:
    response = client.patch(f"/api/crm/leads/{lead_id}", json={"crm_status": status})
    assert response.status_code == 200, response.text
    return response.json()


def add_reminder(client, lead_id: int, due: datetime, text="Передзвонити") -> dict:
    response = client.post(f"/api/crm/leads/{lead_id}/reminders",
                           json={"due_at": iso(due), "text": text})
    assert response.status_code == 201, response.text
    return response.json()


def noon_offset(now=None) -> int:
    """A tz_offset (as Date.getTimezoneOffset()) at which the local time is 12:00 now.

    Tests of "today" then never cross a local midnight, whatever the real time is.
    """
    now = now or utcnow()
    minutes = now.hour * 60 + now.minute
    return minutes - 12 * 60


def hours(value: float) -> timedelta:
    return timedelta(hours=value)


def error_code(response) -> str:
    return response.json()["error"]["code"]
