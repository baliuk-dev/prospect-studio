"""Stage 12.1 (2.0.1): "My day" with real totals, closing the reminder a logged contact
completes, no doubled reminders (outreach, bulk), small UI fixes, version."""
from datetime import timedelta
from pathlib import Path

from app.core.config import Settings
from app.models.mixins import utcnow
from tests.crm_data import add_reminder, create_lead, error_code, hours, iso, noon_offset

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "frontend" / "static"
TEMPLATES = ROOT / "frontend" / "templates"


def lead_detail(client, lead_id):
    response = client.get(f"/api/crm/leads/{lead_id}")
    assert response.status_code == 200, response.text
    return response.json()


def reminder_state(client, lead_id):
    return {r["id"]: r["is_done"] for r in lead_detail(client, lead_id)["reminders"]}


def test_version_2_0_1(client):
    # 2.1.0 (stage 12.2) keeps 2.0.1 in the docs; the exact current version is checked in
    # tests/test_stage12_2_pages.py.
    version = Settings(_env_file=None).app_version
    assert tuple(int(part) for part in version.split(".")) >= (2, 0, 1)
    assert client.get("/api/health").json()["version"] == version
    for name in ("README.md", "CHANGELOG.md", "PROJECT_STATUS.md"):
        assert "2.0.1" in (ROOT / name).read_text(encoding="utf-8"), name


# ---------- "My day" ----------

def test_my_day_overdue_does_not_hide_today_and_counts_are_totals(client):
    """2.0.0 read overdue and today in one query of 100: with >= 100 overdue reminders the
    today list was empty and the counters showed the loaded rows, not the totals."""
    offset = noon_offset()
    now = utcnow()
    leads = [create_lead(client, f"Лід {n}", phone=f"050 321 54 {10 + n}") for n in range(6)]
    for n, lead in enumerate(leads[:5]):
        add_reminder(client, lead["id"], now - hours(5 - n * 0.5), text=f"Прострочене {n}")
    for n, lead in enumerate(leads[4:]):
        add_reminder(client, lead["id"], now + hours(1 + n * 0.25), text=f"Сьогодні {n}")
    add_reminder(client, leads[0]["id"], now + timedelta(days=2), text="Пізніше")

    full = client.get("/api/today", params={"tz_offset": offset}).json()
    assert full["counts"]["overdue"] == 5 and full["counts"]["today"] == 2
    assert full["counts"]["reminders"] == 7
    assert len(full["overdue"]) == 5 and len(full["today"]) == 2
    assert full["overdue_limit"] == 100 and full["today_limit"] == 100

    short = client.get("/api/today", params={"tz_offset": offset, "overdue_limit": 2}).json()
    assert [item["title"] for item in short["overdue"]] == ["Прострочене 0", "Прострочене 1"]
    assert short["counts"]["overdue"] == 5  # the total, not the 2 shown
    assert [item["title"] for item in short["today"]] == ["Сьогодні 0", "Сьогодні 1"]
    assert short["overdue_limit"] == 2

    more = client.get("/api/today", params={"tz_offset": offset, "overdue_limit": 4,
                                            "today_limit": 1}).json()
    assert len(more["overdue"]) == 4 and len(more["today"]) == 1
    assert more["counts"]["today"] == 2

    # the same numbers as the agenda («Заплановані дії»)
    agenda = client.get("/api/crm/reminders", params={"scope": "today",
                                                   "tz_offset": offset}).json()
    assert agenda["counts"]["overdue"] == 5 and agenda["counts"]["today"] == 2


def test_my_day_limits_are_validated(client):
    assert client.get("/api/today", params={"overdue_limit": 0}).status_code == 422
    assert client.get("/api/today", params={"today_limit": 1001}).status_code == 422
    assert client.get("/api/today", params={"today_limit": 1000}).status_code == 200


def test_my_day_service_limit_applies_per_list(db):
    from app.models import Business, Reminder
    from app.services.today import my_day

    now = utcnow()
    business = Business(name="Кава", name_normalized="кава", crm_status="NEW",
                        priority="MEDIUM")
    db.add(business)
    db.flush()
    for n in range(6):
        db.add(Reminder(business_id=business.id, due_at=now - hours(6 - n), text=f"Старе {n}",
                        is_done=False))
    db.add(Reminder(business_id=business.id, due_at=now + hours(1), text="Нове",
                    is_done=False))
    db.commit()
    out = my_day(db, tz_offset=noon_offset(), limit=3)
    assert len(out.overdue) == 3 and out.counts.overdue == 6
    assert [item.title for item in out.today] == ["Нове"] and out.counts.today == 1


# ---------- closing the reminder with the logged result ----------

def test_outreach_closes_chosen_reminders_in_the_same_request(client):
    now = utcnow()
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    late = add_reminder(client, lead["id"], now - hours(3), text="Передзвонити")
    soon = add_reminder(client, lead["id"], now + hours(1), text="Надіслати демо")
    later = add_reminder(client, lead["id"], now + timedelta(days=3), text="Уточнити бюджет")
    url = f"/api/crm/leads/{lead['id']}/outreach"
    out = client.post(url, json={"channel": "PHONE", "outcome": "CALLBACK",
                                 "close_reminder_ids": [late["id"], soon["id"], late["id"]]})
    assert out.status_code == 201, out.text
    assert out.json()["closed_reminders"] == [late["id"], soon["id"]]
    assert reminder_state(client, lead["id"]) == {late["id"]: True, soon["id"]: True,
                                                  later["id"]: False}
    history = client.get(f"/api/crm/leads/{lead['id']}/history").json()
    done = [a for a in history if a["entity_type"] == "reminder" and a["action"] == "done"]
    assert {a["entity_id"] for a in done} == {late["id"], soon["id"]}

    # an already closed reminder is left as it is (e.g. closed in another tab)
    again = client.post(url, json={"channel": "PHONE", "outcome": "NO_ANSWER",
                                   "close_reminder_ids": [late["id"]]})
    assert again.status_code == 201 and again.json()["closed_reminders"] == []


def test_outreach_refuses_a_reminder_of_another_lead_and_changes_nothing(client):
    now = utcnow()
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    other = create_lead(client, "Чай", phone="050 321 54 77")
    foreign = add_reminder(client, other["id"], now - hours(1))
    before = len(lead_detail(client, lead["id"])["interactions"])
    out = client.post(f"/api/crm/leads/{lead['id']}/outreach",
                      json={"channel": "PHONE", "outcome": "NO_ANSWER",
                            "close_reminder_ids": [foreign["id"]]})
    assert out.status_code == 422
    assert len(lead_detail(client, lead["id"])["interactions"]) == before
    assert reminder_state(client, other["id"]) == {foreign["id"]: False}
    missing = client.post(f"/api/crm/leads/{lead['id']}/outreach",
                          json={"channel": "PHONE", "outcome": "NO_ANSWER",
                                "close_reminder_ids": [999999]})
    assert missing.status_code == 422
    bad = client.post(f"/api/crm/leads/{lead['id']}/outreach",
                      json={"channel": "PHONE", "outcome": "NO_ANSWER",
                            "close_reminder_ids": [0]})
    assert bad.status_code == 422


def test_outreach_does_not_plan_the_same_reminder_twice_a_day(client):
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    url = f"/api/crm/leads/{lead['id']}/outreach"
    offset = noon_offset()
    due = utcnow() + timedelta(days=1)
    first = client.post(url, json={"channel": "PHONE", "outcome": "NO_ANSWER",
                                   "reminder_due_at": iso(due), "tz_offset": offset}).json()
    assert first["reminder_reused"] is False
    second = client.post(url, json={"channel": "PHONE", "outcome": "NO_ANSWER",
                                    "reminder_due_at": iso(due + hours(0.5)),
                                    "tz_offset": offset}).json()
    assert second["reminder_reused"] is True
    assert second["reminder"]["id"] == first["reminder"]["id"]
    other_text = client.post(url, json={"channel": "PHONE", "outcome": "NO_ANSWER",
                                        "reminder_due_at": iso(due), "tz_offset": offset,
                                        "reminder_text": "Інша справа"}).json()
    assert other_text["reminder_reused"] is False
    other_day = client.post(url, json={"channel": "PHONE", "outcome": "NO_ANSWER",
                                       "reminder_due_at": iso(due + timedelta(days=1)),
                                       "tz_offset": offset}).json()
    assert other_day["reminder_reused"] is False
    open_reminders = [r for r in lead_detail(client, lead["id"])["reminders"] if not r["is_done"]]
    assert len(open_reminders) == 3
    assert len(lead_detail(client, lead["id"])["interactions"]) == 4  # every contact logged


def test_closed_reminder_does_not_block_a_new_one(client):
    """Close today's "call again" and plan the same text: a new reminder is created."""
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    offset = noon_offset()
    current = add_reminder(client, lead["id"], utcnow() + hours(2),
                           text="Зв'язатися ще раз (Телефон)")
    out = client.post(f"/api/crm/leads/{lead['id']}/outreach",
                      json={"channel": "PHONE", "outcome": "NO_ANSWER", "tz_offset": offset,
                            "reminder_due_at": iso(utcnow() + hours(3)),
                            "close_reminder_ids": [current["id"]]}).json()
    assert out["closed_reminders"] == [current["id"]] and out["reminder_reused"] is False
    assert out["reminder"]["id"] != current["id"]


def test_do_not_contact_outcome_with_reminders_to_close(client):
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    late = add_reminder(client, lead["id"], utcnow() - hours(1))
    out = client.post(f"/api/crm/leads/{lead['id']}/outreach",
                      json={"channel": "PHONE", "outcome": "DO_NOT_CONTACT",
                            "close_reminder_ids": [late["id"]]})
    assert out.status_code == 201, out.text
    assert out.json()["crm_status"] == "DO_NOT_CONTACT"
    assert reminder_state(client, lead["id"]) == {late["id"]: True}


def test_manual_interaction_can_close_the_next_action(client):
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    other = create_lead(client, "Чай")
    reminder = add_reminder(client, lead["id"], utcnow() - hours(1))
    foreign = add_reminder(client, other["id"], utcnow() - hours(1))
    url = f"/api/crm/leads/{lead['id']}/interactions"
    refused = client.post(url, json={"kind": "CALL", "text": "Дзвінок",
                                     "close_reminder_ids": [foreign["id"]]})
    assert refused.status_code == 422
    assert lead_detail(client, lead["id"])["interactions"] == []
    added = client.post(url, json={"kind": "CALL", "text": "Дзвінок",
                                   "close_reminder_ids": [reminder["id"]]})
    assert added.status_code == 201, added.text
    assert reminder_state(client, lead["id"]) == {reminder["id"]: True}
    plain = client.post(url, json={"kind": "NOTE", "text": "Нотатка"})
    assert plain.status_code == 201


# ---------- bulk reminder ----------

def test_bulk_reminder_skips_the_same_reminder_on_the_same_day(client):
    leads = [create_lead(client, f"Лід {n}") for n in range(3)]
    ids = [lead["id"] for lead in leads]
    dnc = client.patch(f"/api/crm/leads/{ids[2]}", json={"crm_status": "DO_NOT_CONTACT"})
    assert dnc.status_code == 200
    offset = noon_offset()
    due = utcnow() + timedelta(days=1)
    url = "/api/crm/leads/bulk/reminder"
    first = client.post(url, json={"business_ids": ids, "due_at": iso(due),
                                   "text": "Надіслати демо", "tz_offset": offset}).json()
    assert first["updated"] == 2 and first["skipped_dnc"] == 1
    assert first["skipped_duplicate"] == 0
    again = client.post(url, json={"business_ids": ids, "due_at": iso(due + hours(1)),
                                   "text": "  надіслати   ДЕМО ", "tz_offset": offset}).json()
    assert again["updated"] == 0 and again["skipped_duplicate"] == 2
    assert again["skipped_dnc"] == 1
    other_day = client.post(url, json={"business_ids": ids,
                                       "due_at": iso(due + timedelta(days=1)),
                                       "text": "Надіслати демо", "tz_offset": offset}).json()
    assert other_day["updated"] == 2 and other_day["skipped_duplicate"] == 0
    other_text = client.post(url, json={"business_ids": ids, "due_at": iso(due),
                                        "text": "Подзвонити"}).json()
    assert other_text["updated"] == 2
    for lead_id in ids[:2]:
        assert len([r for r in lead_detail(client, lead_id)["reminders"]
                    if not r["is_done"]]) == 3


def test_bulk_reminder_counts_a_done_reminder_as_free(client):
    lead = create_lead(client, "Кава")
    due = utcnow() + timedelta(days=1)
    reminder = add_reminder(client, lead["id"], due, text="Надіслати демо")
    client.patch(f"/api/crm/reminders/{reminder['id']}", json={"is_done": True})
    out = client.post("/api/crm/leads/bulk/reminder",
                      json={"business_ids": [lead["id"]], "due_at": iso(due),
                            "text": "Надіслати демо", "tz_offset": noon_offset()}).json()
    assert out["updated"] == 1 and out["skipped_duplicate"] == 0
    bad = client.post("/api/crm/leads/bulk/reminder",
                      json={"business_ids": [lead["id"]], "due_at": iso(due),
                            "text": "x", "tz_offset": 5000})
    assert bad.status_code == 422 and error_code(bad) == "validation_error"


# ---------- UI (static checks; the browser checks are in QA_CHECKLIST.md) ----------

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_ui_pieces_are_in_place():
    card = read(TEMPLATES / "lead_card.html")
    fold = card.split('id="lc-int-add"', 1)[1].split("</details>", 1)[0]
    assert "Додати запис вручну" in fold and 'id="lc-int-form"' in fold
    sales = read(STATIC / "css" / "sales.css")
    bar = next(line for line in sales.splitlines() if line.startswith(".pe-save {"))
    assert "background: var(--surface)" not in bar and "backdrop-filter" in bar
    editor = read(STATIC / "js" / "demo-editor.js")
    assert "Додатково: внутрішнє посилання застосунку" in editor
    client_tab = editor.split("function renderClient()", 1)[1]
    client_tab = client_tab.split("async function exportZip", 1)[0]
    assert client_tab.index("publishBlock()") < client_tab.index("shareFold()")
    today = read(STATIC / "js" / "today.js")
    assert "overdue_limit" in today and "Показати ще" in today and "?reminder=" in today
    comms = read(STATIC / "js" / "lead-comms.js")
    assert "close_reminder_ids" in comms and "Оновити публікацію" in comms
    leads = read(STATIC / "js" / "leads.js")
    assert "close_reminder_ids" in leads and "tz_offset: C.tzOffset()" in leads
    assert "skipped_duplicate" in read(STATIC / "js" / "crm-common.js")
    assert "demoHint" in read(STATIC / "js" / "proposal-editor.js")
