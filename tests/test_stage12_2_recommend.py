"""Stage 12.2 (2.1.0): the recommended message template of a lead.

Rules over stored facts only (app/services/comms/recommend.py): DO_NOT_CONTACT blocks every
contact action; a refusal gives no recommendation to contact again; a client needs no
first-contact text; a fresh published demo that was not sent yet → «Демо-сайт готовий»; no
contact yet → «Знайомство»; a request to call back or an unanswered attempt after a pause
→ «Нагадування після паузи». Nothing is sent and nothing in the CRM changes."""
from datetime import timedelta

import pytest

from app.models.mixins import utcnow
from tests.crm_data import iso, set_status
from tests.demo_data import create_business, create_demo
from tests.test_stage12_1_client_link import PROFILE, TUNNEL, publish, set_tunnel

WRITTEN = {"VIBER", "TELEGRAM", "WHATSAPP", "SMS", "EMAIL", "INSTAGRAM", "FACEBOOK"}


def recommend(client, lead_id, **params):
    response = client.get(f"/api/crm/leads/{lead_id}/recommendation", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def outreach(client, lead_id, outcome, *, days_ago=0.0, direction="OUTBOUND", channel="VIBER"):
    body = {"channel": channel, "direction": direction, "outcome": outcome,
            "occurred_at": iso(utcnow() - timedelta(days=days_ago))}
    response = client.post(f"/api/crm/leads/{lead_id}/outreach", json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture()
def lead(client):
    assert client.put("/api/comms/profile", json=PROFILE).status_code == 200
    return create_business(client, "Кава на Ринку")


def test_no_contact_yet_recommends_the_introduction(client, lead):
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "intro" and rec["label"] == "Знайомство"
    assert rec["template_name"].startswith("Знайомство") and rec["template_id"]
    assert rec["channel"] in WRITTEN and rec["channel_label"]
    assert "ще не було" in rec["reason"]
    assert rec["contact_allowed"] is True and rec["recontact_advised"] is True
    assert rec["forced"] is False and rec["warnings"] == []


def test_without_any_contact_it_says_what_is_missing(client):
    bare = create_business(client, "Без контактів", phone=None)
    rec = recommend(client, bare["id"])
    assert rec["intent"] == "intro" and rec["channel"] is None
    assert any("Немає контакту" in warning for warning in rec["warnings"])


def test_do_not_contact_blocks_everything(client, lead):
    set_status(client, lead["id"], "DO_NOT_CONTACT")
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "blocked" and rec["contact_allowed"] is False
    assert rec["template_id"] is None and rec["channel"] is None
    assert "не контактувати" in rec["reason"].lower()
    forced = recommend(client, lead["id"], intent="demo_ready")  # Demo Studio cannot override
    assert forced["intent"] == "blocked" and forced["template_id"] is None


def test_rejected_status_gives_no_recontact_advice(client, lead):
    set_status(client, lead["id"], "REJECTED")
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "none" and rec["template_id"] is None
    assert rec["recontact_advised"] is False and rec["contact_allowed"] is True
    assert "Відмова" in rec["reason"]


def test_not_interested_answer_gives_no_recontact_advice(client, lead):
    outreach(client, lead["id"], "NO_ANSWER", days_ago=9)
    outreach(client, lead["id"], "NOT_INTERESTED", days_ago=8, direction="INBOUND")
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "none" and rec["recontact_advised"] is False
    assert "Не цікаво" in rec["reason"]


def test_client_needs_no_first_contact_template(client, lead):
    set_status(client, lead["id"], "CLIENT")
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "none" and "клієнт" in rec["reason"]


def test_unanswered_attempt_after_a_pause_recommends_the_follow_up(client, lead):
    outreach(client, lead["id"], "NO_ANSWER", days_ago=6)
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "follow_up" and rec["template_name"].startswith("Нагадування")
    assert "без відповіді" in rec["reason"]


def test_recent_attempt_says_wait(client, lead):
    outreach(client, lead["id"], "SENT", days_ago=1)
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "none" and "зачекай" in rec["reason"]


def test_callback_request_after_a_pause(client, lead):
    outreach(client, lead["id"], "SENT", days_ago=8)
    outreach(client, lead["id"], "CALLBACK", days_ago=7, direction="INBOUND")
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "follow_up" and "пізніше" in rec["reason"]
    outreach(client, lead["id"], "REPLIED", days_ago=0.5, direction="INBOUND")
    assert recommend(client, lead["id"])["intent"] == "none"  # the client answered just now


def test_fresh_published_demo_recommends_demo_ready_until_sent(client, lead):
    outreach(client, lead["id"], "SENT", days_ago=2)  # an earlier introduction
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    page = publish(client, demo["id"])
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "demo_ready" and rec["demo_id"] == demo["id"]
    assert rec["template_name"] == "Демо-сайт готовий" and "ще не надсилалося" in rec["reason"]
    composed = client.get(f"/api/crm/leads/{lead['id']}/compose",
                          params={"channel": rec["channel"], "template_id": rec["template_id"]})
    assert composed.status_code == 200 and page["url"] in composed.json()["text"]
    outreach(client, lead["id"], "SENT")  # the demo was sent
    assert recommend(client, lead["id"])["intent"] != "demo_ready"


def test_unpublished_demo_is_not_a_reason_for_demo_ready(client, lead):
    create_demo(client, lead["id"])
    assert recommend(client, lead["id"])["intent"] == "intro"


def test_forced_demo_ready_from_demo_studio(client, lead):
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    publish(client, demo["id"])
    outreach(client, lead["id"], "SENT")  # already sent once: the rules would not pick it
    rec = recommend(client, lead["id"], intent="demo_ready", demo_id=demo["id"])
    assert rec["forced"] is True and rec["intent"] == "demo_ready"
    assert rec["demo_id"] == demo["id"] and rec["template_name"] == "Демо-сайт готовий"
    assert rec["reason"].startswith("Демо опубліковано")


def test_forced_demo_ready_without_publication_warns(client, lead):
    demo = create_demo(client, lead["id"])
    rec = recommend(client, lead["id"], intent="demo_ready", demo_id=demo["id"])
    assert rec["intent"] == "demo_ready" and rec["warnings"]
    page = publish(client, demo["id"])  # without a public address: this computer only
    assert page["url"].startswith("http://127.0.0.1:")
    rec = recommend(client, lead["id"], intent="demo_ready", demo_id=demo["id"])
    assert any("Публічні сторінки" in warning or "комп'ютер" in warning
               for warning in rec["warnings"]), rec["warnings"]


def test_outdated_publication_is_warned(client, lead):
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    publish(client, demo["id"])
    detail = client.get(f"/api/demo-studio/demos/{demo['id']}").json()
    spec = detail["site_spec"]
    spec["meta"]["title"] = "Нова назва"
    saved = client.put(f"/api/demo-studio/demos/{demo['id']}/spec",
                       json={"spec": spec, "revision": detail["revision"]})
    assert saved.status_code == 200, saved.text
    rec = recommend(client, lead["id"], intent="demo_ready", demo_id=demo["id"])
    assert any("змінено після публікації" in warning for warning in rec["warnings"])


def test_a_demo_of_another_lead_is_refused(client, lead):
    other = create_business(client, "Інший бізнес", phone="+380671112233")
    foreign = create_demo(client, other["id"])
    response = client.get(f"/api/crm/leads/{lead['id']}/recommendation",
                          params={"intent": "demo_ready", "demo_id": foreign["id"]})
    assert response.status_code == 422 and "не належить" in response.text
    composed = client.get(f"/api/crm/leads/{lead['id']}/compose",
                          params={"channel": "VIBER", "demo_id": foreign["id"]})
    assert composed.status_code == 422 and "не належить" in composed.text


@pytest.mark.parametrize("params", [{"intent": "spam"}, {"demo_id": 0}, {"demo_id": "x"}])
def test_bad_parameters(client, lead, params):
    response = client.get(f"/api/crm/leads/{lead['id']}/recommendation", params=params)
    assert response.status_code == 422


def test_unknown_lead(client):
    assert client.get("/api/crm/leads/987654/recommendation").status_code == 404


def test_missing_template_gives_a_hint(client, lead):
    for template in client.get("/api/comms/templates").json():
        if template["name"].startswith("Знайомство"):
            off = client.patch(f"/api/comms/templates/{template['id']}", json={"is_active": False})
            assert off.status_code == 200, off.text
    rec = recommend(client, lead["id"])
    assert rec["intent"] == "intro" and rec["template_id"] is None
    assert "Шаблону «Знайомство» немає" in rec["hint"]


def test_recommendation_changes_nothing(client, lead):
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    publish(client, demo["id"])
    before = client.get(f"/api/crm/leads/{lead['id']}").json()
    for params in ({}, {"intent": "demo_ready", "demo_id": demo["id"]}, {"intent": "intro"}):
        recommend(client, lead["id"], **params)
    after = client.get(f"/api/crm/leads/{lead['id']}").json()
    assert after == before  # status, priority, interactions, reminders: unchanged
    assert after["crm_status"] == "NEW"


def test_demo_link_of_the_chosen_demo_in_compose(client, lead):
    set_tunnel(client)
    first = create_demo(client, lead["id"])
    second = create_demo(client, lead["id"])
    first_page = publish(client, first["id"])
    second_page = publish(client, second["id"])
    template = next(t for t in client.get("/api/comms/templates").json()
                    if t["name"] == "Демо-сайт готовий")
    for demo, page in ((first, first_page), (second, second_page)):
        composed = client.get(f"/api/crm/leads/{lead['id']}/compose",
                              params={"channel": "VIBER", "template_id": template["id"],
                                      "demo_id": demo["id"]})
        assert composed.status_code == 200, composed.text
        text = composed.json()["text"]
        assert page["url"] in text and TUNNEL in text
        assert "127.0.0.1" not in text and "localhost" not in text and "0.0.0.0" not in text
