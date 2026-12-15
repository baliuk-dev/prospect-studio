"""Stage 12.2 (2.1.0): the lead queue.

The server side is one read-only call: /api/crm/leads/ids with the list's own sort gives
the ids in exactly the order the person sees them, and skip_dnc leaves «Не контактувати»
out. The snapshot itself lives in the browser (tests/js/lead-queue.test.js): creating it,
the order, previous / next, F5, Alt+← / Alt+→, the end, a missing lead, later filter
changes. Starting or walking a queue never changes a lead."""
from pathlib import Path

import pytest

from app.models.mixins import utcnow
from tests.crm_data import add_reminder, create_lead, hours, set_status
from tests.test_demo_frontend_js import JS_DIR, NODE, node_test

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "frontend" / "static" / "js"


def ids(client, **params):
    response = client.get("/api/crm/leads/ids", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def listed(client, **params):
    response = client.get("/api/crm/leads", params={"limit": 50, **params})
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


@pytest.fixture()
def leads(client):
    made = {name: create_lead(client, name, city_name=city)["id"] for name, city in (
        ("Вишня", "Львів"), ("Арка", "Київ"), ("Дуб", "Львів"), ("Бузок", "Львів"),
        ("Горіх", "Київ"))}
    set_status(client, made["Дуб"], "DO_NOT_CONTACT")
    set_status(client, made["Горіх"], "INTERESTED")
    return made


@pytest.mark.parametrize("sort, direction", [("name", "asc"), ("name", "desc"),
                                             ("updated", "desc"), ("created", "asc"),
                                             ("status", "asc"), ("priority", "desc")])
def test_ids_come_in_the_list_order(client, leads, sort, direction):
    expected = listed(client, sort=sort, direction=direction)
    got = ids(client, sort=sort, direction=direction)
    assert got["ids"] == expected and got["total"] == 5 and got["truncated"] is False


def test_filters_apply_and_dnc_can_be_left_out(client, leads):
    lviv = ids(client, city="Львів", sort="name", direction="asc")
    assert lviv["ids"] == [leads["Бузок"], leads["Вишня"], leads["Дуб"]]
    queue = ids(client, city="Львів", sort="name", direction="asc", skip_dnc="true")
    assert queue["ids"] == [leads["Бузок"], leads["Вишня"]] and queue["total"] == 2
    only_dnc = ids(client, crm_status="DO_NOT_CONTACT", skip_dnc="true")
    assert only_dnc == {"ids": [], "total": 0, "truncated": False}


def test_without_sort_bulk_actions_keep_the_id_order(client, leads):
    assert ids(client)["ids"] == sorted(leads.values())  # unchanged for bulk actions


@pytest.mark.parametrize("params", [{"sort": "drop table"}, {"direction": "up"},
                                    {"skip_dnc": "maybe"}, {"crm_status": "WHATEVER"}])
def test_bad_parameters_are_refused(client, leads, params):
    assert client.get("/api/crm/leads/ids", params=params).status_code == 422


def test_building_a_queue_changes_nothing(client, leads):
    lead_id = leads["Вишня"]
    add_reminder(client, lead_id, utcnow() + hours(2))
    before = client.get(f"/api/crm/leads/{lead_id}").json()
    for _ in range(3):
        ids(client, sort="name", direction="asc", skip_dnc="true")
    after = client.get(f"/api/crm/leads/{lead_id}").json()
    assert after == before
    assert len(after["reminders"]) == 1  # no reminder is created or doubled


def test_queue_script_is_loaded_where_the_queue_is_used(client, leads):
    script = '<script src="/static/js/lead-queue.js"'
    for path in ("/leads", "/today", f"/leads/{leads['Вишня']}"):
        page = client.get(path)
        assert page.status_code == 200 and script in page.text, path
    card = client.get(f"/leads/{leads['Вишня']}").text
    assert card.index("/static/js/lead-queue.js") > card.index("/static/js/crm-common.js")


def test_queue_controls_are_on_the_pages(client):
    leads_page = client.get("/leads").text
    for marker in ('id="ld-queue-start"', "data-lq-resume", "Почати чергу"):
        assert marker in leads_page, marker
    today = client.get("/today").text
    for marker in ('id="td-queue-start"', 'id="td-queue-resume"', "Почати чергу"):
        assert marker in today, marker


def test_queue_card_bar_texts_and_safety():
    source = (JS / "lead-queue.js").read_text(encoding="utf-8")
    for text in ("‹ Попередній", "Наступний ›", " з ", "Результат збережено", "Наступний лід →",
                 "Усі ліди оброблено", "Завершити чергу", "пропущено в черзі", "Продовжити чергу",
                 "ps:outcome-logged", "ps:lead-missing", "localStorage"):
        assert text in source, text
    assert "innerHTML" not in source and "insertAdjacentHTML" not in source
    leads_js = (JS / "leads.js").read_text(encoding="utf-8")
    assert 'skip_dnc: "true"' in leads_js  # «Не контактувати» never enters a queue
    today_js = (JS / "today.js").read_text(encoding="utf-8")
    assert "PS.queue.start" in today_js


@pytest.mark.skipif(NODE is None, reason="Node.js не встановлено: JS-тести черги пропущено")
def test_queue_core_in_node():
    node_test(JS_DIR / "lead-queue.test.js")
