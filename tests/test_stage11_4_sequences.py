"""Stage 11.4: sequences of touches (steps with intervals, stop on reply / status / DNC,
pause, postpone), "My day", notifications and the channel interface."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.models.mixins import utcnow
from app.services.notify import channels, scanner
from app.services.sequences.common import due_after
from tests.crm_data import add_reminder, create_lead, error_code, noon_offset, set_status


def sequence(client, steps=None, **fields) -> dict:
    body = {"name": "Тест", "steps": steps or [
        {"delay_days": 0, "channel": "PHONE", "title": "Подзвонити"},
        {"delay_days": 2, "channel": "VIBER", "title": "Написати"},
    ], **fields}
    response = client.post("/api/sequences", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def enroll(client, sequence_id, *ids) -> dict:
    response = client.post(f"/api/sequences/{sequence_id}/enroll",
                           json={"business_ids": list(ids)})
    assert response.status_code == 200, response.text
    return response.json()


def state(client, lead_id) -> dict:
    response = client.get(f"/api/crm/leads/{lead_id}/sequence")
    assert response.status_code == 200, response.text
    return response.json()


def history(client, lead_id) -> list[str]:
    return [item["summary"] for item in client.get(
        f"/api/crm/leads/{lead_id}").json()["activity"]]


def sql(statement: str, **params) -> None:
    with get_session_factory()() as db:
        db.execute(text(statement), params)
        db.commit()


# ---------- pure ----------

def test_due_after_is_right_away_or_at_the_step_hour_of_a_later_day():
    base = datetime(2026, 11, 4, 15, 30, tzinfo=timezone.utc)
    assert due_after(base, 0, 9) == base
    due = due_after(base, 2, 9).astimezone()  # local time of this computer
    assert due.hour == 9 and due.minute == 0
    assert due.date() == (base.astimezone() + timedelta(days=2)).date()


# ---------- sequences ----------

def test_example_sequence_and_validation(client):
    items = client.get("/api/sequences").json()
    example = items[0]
    assert example["name"] == "Знайомство без сайту: 3 дотики"
    assert [s["channel"] for s in example["steps"]] == ["PHONE", "VIBER", "VIBER"]
    assert all(s["template_name"] for s in example["steps"])
    assert example["total_days"] == 6 and example["stop_on_reply"] is True
    assert "INTERESTED" in example["stop_statuses"]

    templates = {t["name"]: t for t in client.get("/api/comms/templates").json()}
    script = templates["Скрипт дзвінка: перший контакт"]
    bad = client.post("/api/sequences", json={"name": "x", "steps": [
        {"channel": "VIBER", "title": "a", "template_id": script["id"]}]})
    assert bad.status_code == 422 and "іншого каналу" in bad.json()["error"]["message"]
    assert client.post("/api/sequences", json={"name": "x", "steps": []}).status_code == 422
    assert client.post("/api/sequences", json={"name": "x", "steps": [
        {"channel": "VIBER", "title": "a", "template_id": 9999}]}).status_code == 422
    ok = sequence(client, name="  Ще одна  ", steps=[
        {"channel": "EMAIL", "title": "Лист", "template_id": templates[
            "Знайомство: немає сайту"]["id"]}])
    assert ok["name"] == "Ще одна" and ok["steps"][0]["template_name"]
    changed = client.patch(f"/api/sequences/{ok['id']}", json={
        "is_active": False, "steps": [{"channel": "PHONE", "title": "Дзвінок", "delay_days": 1},
                                      {"channel": "SMS", "title": "SMS", "delay_days": 3}]})
    assert changed.status_code == 200
    assert [s["position"] for s in changed.json()["steps"]] == [0, 1]
    assert changed.json()["is_active"] is False
    assert client.delete(f"/api/sequences/{ok['id']}").status_code == 204
    assert client.get(f"/api/sequences/{ok['id']}").status_code == 404


def test_enroll_skips_dnc_busy_stop_status_and_missing_leads(client):
    seq = sequence(client)
    a = create_lead(client, "А", phone="067 345 12 81")
    b = create_lead(client, "Б", phone="067 345 12 82")
    c = create_lead(client, "В", phone="067 345 12 83")
    set_status(client, b["id"], "DO_NOT_CONTACT")
    set_status(client, c["id"], "CLIENT")
    result = enroll(client, seq["id"], a["id"], a["id"], b["id"], c["id"], 9999)
    assert result["enrolled"] == 1 and result["skipped_dnc"] == 1
    assert result["skipped_status"] == 1 and result["skipped_missing"] == 1
    again = enroll(client, seq["id"], a["id"])
    assert again["enrolled"] == 0 and again["skipped_open"] == 1
    other = sequence(client, name="Інша")
    assert enroll(client, other["id"], a["id"])["skipped_open"] == 1  # one at a time

    client.patch(f"/api/sequences/{other['id']}", json={"is_active": False})
    off = client.post(f"/api/sequences/{other['id']}/enroll", json={"business_ids": [c["id"]]})
    assert off.status_code == 422
    # a sequence with open enrollments cannot be deleted
    busy = client.delete(f"/api/sequences/{seq['id']}")
    assert busy.status_code == 422 and error_code(busy) == "sequence_in_use"
    assert "Додано до послідовності «Тест»" in history(client, a["id"])


def test_steps_are_done_in_order_and_the_last_one_completes(client):
    seq = sequence(client)
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    enroll(client, seq["id"], lead["id"])
    current = state(client, lead["id"])["current"]
    assert current["status"] == "ACTIVE" and current["is_due"] is True
    assert current["next_step"]["channel"] == "PHONE" and current["steps_total"] == 2

    url = f"/api/sequences/enrollments/{current['id']}"
    done = client.post(f"{url}/complete", json={"expected_step": 0})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["step_index"] == 1 and body["steps_done"] == 1 and body["is_due"] is False
    due = datetime.fromisoformat(body["next_due_at"]).astimezone()
    assert due.hour == get_settings().sequence_step_hour
    # the same click again (another tab): conflict, nothing done twice
    twice = client.post(f"{url}/complete", json={"expected_step": 0})
    assert twice.status_code == 409

    postponed = client.post(f"{url}/postpone", json={"days": 3}).json()
    assert datetime.fromisoformat(postponed["next_due_at"]) > datetime.fromisoformat(
        body["next_due_at"])
    skipped = client.post(f"{url}/skip", json={"expected_step": 1}).json()
    assert skipped["status"] == "COMPLETED" and skipped["steps_done"] == 1
    assert skipped["next_due_at"] is None
    texts = history(client, lead["id"])
    assert any(t.startswith("Крок послідовності виконано: «Тест», крок 1 з 2") for t in texts)
    assert any(t.startswith("Крок послідовності пропущено") for t in texts)
    assert "Послідовність «Тест» завершено" in texts
    after = state(client, lead["id"])
    assert after["current"] is None and after["history"][0]["status"] == "COMPLETED"
    assert after["can_enroll"] is True


def test_an_outgoing_touch_does_the_due_step_and_a_reply_stops(client):
    seq = sequence(client)
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    enroll(client, seq["id"], lead["id"])
    outreach = f"/api/crm/leads/{lead['id']}/outreach"
    assert client.post(outreach, json={"channel": "PHONE", "outcome": "NO_ANSWER"}
                       ).status_code == 201
    current = state(client, lead["id"])["current"]
    assert current["step_index"] == 1 and current["steps_done"] == 1
    # the next step is not due yet: another touch does not skip it
    client.post(outreach, json={"channel": "VIBER", "outcome": "SENT"})
    assert state(client, lead["id"])["current"]["step_index"] == 1

    reply = client.post(outreach, json={"channel": "VIBER", "direction": "INBOUND",
                                        "outcome": "REPLIED"})
    assert reply.status_code == 201
    got = state(client, lead["id"])
    assert got["current"] is None
    assert got["history"][0]["status"] == "STOPPED"
    assert got["history"][0]["stop_reason"] == "REPLIED"
    assert got["history"][0]["stop_reason_label"] == "клієнт відповів"
    assert "Послідовність «Тест» зупинено: клієнт відповів" in history(client, lead["id"])


def test_old_interaction_api_reply_and_stop_on_reply_off(client):
    keep = sequence(client, name="Не зупиняти", stop_on_reply=False)
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    enroll(client, keep["id"], lead["id"])
    client.post(f"/api/crm/leads/{lead['id']}/interactions",
                json={"kind": "CLIENT_REPLY", "text": "Клієнт написав"})
    assert state(client, lead["id"])["current"]["status"] == "ACTIVE"

    other = create_lead(client, "Чай", phone="050 321 54 77")
    seq = sequence(client)
    enroll(client, seq["id"], other["id"])
    client.post(f"/api/crm/leads/{other['id']}/interactions",
                json={"kind": "CLIENT_REPLY", "text": "Клієнт написав"})
    assert state(client, other["id"])["history"][0]["stop_reason"] == "REPLIED"


@pytest.mark.parametrize("status, reason", [("INTERESTED", "STATUS"),
                                            ("DO_NOT_CONTACT", "DNC")])
def test_status_and_dnc_stop_right_away(client, status, reason):
    seq = sequence(client)
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    enroll(client, seq["id"], lead["id"])
    set_status(client, lead["id"], status)
    got = state(client, lead["id"])
    assert got["current"] is None and got["history"][0]["stop_reason"] == reason
    if status == "DO_NOT_CONTACT":
        assert got["can_enroll"] is False and got["blocked_reason"]


def test_bulk_status_and_other_paths_are_reconciled(client):
    seq = sequence(client)
    a = create_lead(client, "А", phone="067 345 12 81")
    b = create_lead(client, "Б", phone="067 345 12 82")
    enroll(client, seq["id"], a["id"], b["id"])
    bulk = client.post("/api/crm/leads/bulk/status",
                       json={"business_ids": [a["id"]], "crm_status": "REJECTED"})
    assert bulk.status_code == 200
    assert state(client, a["id"])["history"][0]["stop_reason"] == "STATUS"
    # a path without hooks (direct SQL): the next read reconciles it
    sql("UPDATE businesses SET crm_status = 'DO_NOT_CONTACT' WHERE id = :id", id=b["id"])
    seqs = client.get("/api/sequences").json()
    stats = next(s for s in seqs if s["id"] == seq["id"])["stats"]
    assert stats["stopped"] == 2 and stats["active"] == 0
    assert state(client, b["id"])["history"][0]["stop_reason"] == "DNC"


def test_pause_resume_and_manual_stop(client):
    seq = sequence(client)
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    enroll(client, seq["id"], lead["id"])
    current = state(client, lead["id"])["current"]
    url = f"/api/sequences/enrollments/{current['id']}"
    paused = client.post(f"{url}/pause").json()
    assert paused["status"] == "PAUSED" and paused["is_due"] is False
    assert client.post(f"{url}/complete").status_code == 409  # paused: nothing to do
    assert client.post(f"{url}/pause").status_code == 409
    # a paused lead is not in "My day"
    today = client.get("/api/today", params={"tz_offset": noon_offset()}).json()
    assert not [i for i in today["today"] + today["overdue"] if i["type"] == "step"]
    resumed = client.post(f"{url}/resume").json()
    assert resumed["status"] == "ACTIVE"
    stopped = client.post(f"{url}/stop").json()
    assert stopped["status"] == "STOPPED" and stopped["stop_reason"] == "MANUAL"
    assert client.post(f"{url}/resume").status_code == 409
    assert client.post(f"{url}/dance").status_code == 422


def test_dnc_blocks_doing_a_step(client):
    seq = sequence(client)
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    enroll(client, seq["id"], lead["id"])
    current = state(client, lead["id"])["current"]
    sql("UPDATE businesses SET crm_status = 'DO_NOT_CONTACT' WHERE id = :id", id=lead["id"])
    response = client.post(f"/api/sequences/enrollments/{current['id']}/complete")
    assert response.status_code == 409 and error_code(response) == "do_not_contact"
    assert state(client, lead["id"])["history"][0]["stop_reason"] == "DNC"


# ---------- my day ----------

def test_my_day_lists_overdue_today_replies_and_steps(client):
    offset = noon_offset()
    now = utcnow()
    seq = sequence(client)
    a = create_lead(client, "Аптека", phone="067 345 12 81")
    b = create_lead(client, "Бар", phone="067 345 12 82")
    c = create_lead(client, "Віста", phone="067 345 12 83")
    add_reminder(client, a["id"], now - timedelta(hours=3), "Прострочене")
    add_reminder(client, a["id"], now + timedelta(hours=3), "Сьогодні")
    add_reminder(client, a["id"], now + timedelta(days=3), "Пізніше")
    enroll(client, seq["id"], b["id"])
    enrollment = state(client, b["id"])["current"]["id"]
    sql("UPDATE sequence_enrollments SET next_due_at = :due WHERE id = :id",
        due=now - timedelta(days=2), id=enrollment)
    client.post(f"/api/crm/leads/{c['id']}/outreach",
                json={"channel": "TELEGRAM", "direction": "INBOUND", "outcome": "INTERESTED"})

    body = client.get("/api/today", params={"tz_offset": offset}).json()
    overdue = [(i["type"], i["title"]) for i in body["overdue"]]
    assert ("step", "Подзвонити") in overdue and ("reminder", "Прострочене") in overdue
    assert [(i["type"], i["title"]) for i in body["today"]] == [("reminder", "Сьогодні")]
    step = next(i for i in body["overdue"] if i["type"] == "step")
    assert step["lead"]["name"] == "Бар" and step["channel"] == "PHONE"
    assert step["detail"] == "«Тест», крок 1 з 2" and step["lead"]["main_contact"]
    assert [r["lead"]["name"] for r in body["replies"]] == ["Віста"]
    assert body["counts"]["steps"] == 1 and body["counts"]["replies"] == 1
    assert body["stage11"] is True and body["date"]

    # answering the reply removes it; doing the step counts as done today
    client.post(f"/api/crm/leads/{c['id']}/outreach",
                json={"channel": "TELEGRAM", "outcome": "SENT"})
    client.post(f"/api/sequences/enrollments/{enrollment}/complete")
    body = client.get("/api/today", params={"tz_offset": offset}).json()
    assert body["replies"] == [] and body["counts"]["done_today"] >= 1
    assert body["counts"]["touches_today"] >= 1
    page = client.get("/today")
    assert page.status_code == 200 and "<h1>Мій день</h1>" in page.text
    assert "/static/js/today.js" in page.text


def test_my_day_hot_leads_without_a_plan(client):
    from app.services.scoring import service as scoring

    lead = create_lead(client, "Гаряча", phone="067 345 12 81")
    with get_session_factory()() as db:
        scoring.store(db, [lead["id"]])
        db.execute(text("UPDATE lead_scores SET tier = 'HOT', score = 90 "
                        "WHERE business_id = :id"), {"id": lead["id"]})
        db.commit()
    body = client.get("/api/today").json()
    assert [h["lead"]["name"] for h in body["hot"]] == ["Гаряча"]
    add_reminder(client, lead["id"], utcnow() + timedelta(days=1))
    assert client.get("/api/today").json()["hot"] == []


# ---------- notifications ----------

def test_scan_notifies_due_steps_and_reminders_once(client):
    scanner.forget()
    seq = sequence(client)
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    enroll(client, seq["id"], lead["id"])
    add_reminder(client, lead["id"], utcnow() - timedelta(minutes=5), "Передзвонити")
    add_reminder(client, lead["id"], utcnow() - timedelta(days=5), "Давнє")  # too old
    with get_session_factory()() as db:
        assert scanner.scan(db) == 2
        assert scanner.scan(db) == 0  # dedupe
    feed = client.get("/api/notifications").json()
    kinds = {item["kind"]: item for item in feed["items"]}
    assert set(kinds) == {"STEP", "REMINDER"} and feed["unread"] == 2
    assert kinds["STEP"]["url"] == f"/leads/{lead['id']}?channel=PHONE#cm-connect"
    assert kinds["STEP"]["title"] == "Крок послідовності: Кава"
    assert kinds["REMINDER"]["body"] == "Передзвонити"
    assert feed["poll_seconds"] == get_settings().notify_poll_seconds
    read = client.post("/api/notifications/read", json={"ids": [kinds["STEP"]["id"]]})
    assert read.json() == {"updated": 1}
    assert client.get("/api/notifications").json()["unread"] == 1
    client.post("/api/notifications/read", json={"all": True})
    assert client.get("/api/notifications", params={"unread": True}).json()["items"] == []


def test_dnc_leads_are_not_notified(client):
    scanner.forget()
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    add_reminder(client, lead["id"], utcnow() - timedelta(minutes=5))
    sql("UPDATE businesses SET crm_status = 'DO_NOT_CONTACT' WHERE id = :id", id=lead["id"])
    with get_session_factory()() as db:
        assert scanner.scan(db) == 0


def test_channel_interface_dispatches_and_survives_a_broken_channel(client):
    scanner.forget()
    got = []

    class Fake:
        name = "fake"

        def deliver(self, item):
            got.append(item.title)
            return True

    class Broken:
        name = "broken"

        def deliver(self, item):
            raise RuntimeError("network down")

    channels.register(Fake())
    channels.register(Broken())
    try:
        with pytest.raises(ValueError):
            channels.register(Fake())
        with pytest.raises(TypeError):
            channels.register(object())
        lead = create_lead(client, "Кава", phone="050 321 54 76")
        add_reminder(client, lead["id"], utcnow() - timedelta(minutes=1), "Тест каналу")
        with get_session_factory()() as db:
            assert scanner.scan(db) == 1
            stored = db.execute(text("SELECT channels FROM notifications")).scalar()
        assert got == ["Нагадування: Кава"] and stored == "browser,fake"
    finally:
        channels.unregister("fake")
        channels.unregister("broken")
    assert [c.name for c in channels.channels()] == ["browser"]


def test_pages_and_bell(client):
    page = client.get("/leads/sequences")
    assert page.status_code == 200 and "/static/js/sequences.js" in page.text
    assert page.text.count('aria-current="page"') == 1
    card = client.get("/leads/1").text
    assert "/static/js/lead-sequence.js" in card
    assert 'id="nt-bell"' in client.get("/").text
    leads = client.get("/leads").text
    assert "/static/js/leads-sequences.js" in leads



def test_a_finished_campaign_run_is_notified_once(db):
    from sqlalchemy import select

    from app.models.automation import CampaignRun, RunStatus
    from app.models.sequences import Notification
    from app.schemas.automation import CampaignCreate
    from app.services.campaigns import service as campaigns
    from app.services.campaigns.pipeline import advance
    from tests.discovery_data import FakeSource, category, make_geography, raw
    from tests.discovery_data import run_claimed as run_discovery

    places = make_geography(db)
    campaign = campaigns.create_campaign(db, CampaignCreate(
        name="Кав'ярні Львова", place_ids=[places["lviv"].id],
        category_ids=[category(db, "cafe").id], verify=False))
    run = db.scalar(select(CampaignRun).where(CampaignRun.campaign_id == campaign.id))
    run_discovery(run.discovery_job_id, FakeSource(
        {("Львів", "cafe"): [raw(1, "Кава", phone="+380671234567")]}))
    advance(db)
    advance(db)
    db.expire_all()
    assert db.get(CampaignRun, run.id).status == RunStatus.COMPLETED
    items = list(db.scalars(select(Notification).where(Notification.kind == "CAMPAIGN")))
    assert len(items) == 1
    assert items[0].title == "Кампанія «Кав'ярні Львова» завершена"
    assert items[0].body.startswith("Нових бізнесів: 1")
    assert items[0].url == "/lead-finder/campaigns"
