"""Stage 12.4 (2.2.0): the sales progress of a lead — seven steps from stored facts only.

A created demo is not a sent demo; indirect facts give «Ймовірно надіслано»; nothing is
invented and reading the progress never changes the lead (no CRM status, no activity).
No network anywhere."""
from datetime import timedelta

from sqlalchemy import func, select

from app.database.session import get_session_factory
from app.models import Business
from app.models.crm import ActivityLog
from app.models.mixins import utcnow
from tests.crm_data import create_lead, error_code, iso, set_status
from tests.demo_data import create_business, create_demo
from tests.test_stage11_5_sales import ITEM, patch, proposal, status
from tests.test_stage12_1_client_link import PROFILE, publish, set_tunnel
from tests.test_stage12_2_recommend import outreach


def progress(client, lead_id) -> dict:
    response = client.get(f"/api/crm/leads/{lead_id}/progress")
    assert response.status_code == 200, response.text
    return response.json()


def steps(body) -> dict:
    return {s["key"]: s for s in body["steps"]}


def states(body) -> dict:
    return {s["key"]: s["state"] for s in body["steps"]}


def message(client, lead_id, text, *, days_ago=0.0, direction="OUTBOUND", outcome="SENT"):
    body = {"channel": "VIBER", "direction": direction, "outcome": outcome, "text": text,
            "occurred_at": iso(utcnow() - timedelta(days=days_ago))}
    response = client.post(f"/api/crm/leads/{lead_id}/outreach", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def ready_lead(client, name="Кава на Ринку"):
    assert client.put("/api/comms/profile", json=PROFILE).status_code == 200
    return create_business(client, name)


def snapshot(lead_id):
    with get_session_factory()() as db:
        business = db.get(Business, lead_id)
        logs = db.scalar(select(func.count(ActivityLog.id)))
        return (business.crm_status, business.website_status, business.updated_at, logs)


def test_new_lead_has_only_the_found_step(client):
    lead = ready_lead(client)
    body = progress(client, lead["id"])
    assert [s["key"] for s in body["steps"]] == [
        "found", "site_checked", "contacted", "demo_created", "demo_sent", "proposal",
        "deal_closed"]
    assert [s["label"] for s in body["steps"]] == [
        "Бізнес знайдений", "Сайт перевірений", "Контакт встановлений", "Демо створене",
        "Демо надіслане", "КП підготовлена", "Угода закрита"]
    assert states(body) == {"found": "done", "site_checked": "not_confirmed",
                            "contacted": "not_confirmed", "demo_created": "not_confirmed",
                            "demo_sent": "not_confirmed", "proposal": "not_confirmed",
                            "deal_closed": "not_confirmed"}
    assert all(s["state_label"] == "Не підтверджено" for s in body["steps"][1:])
    assert body["current"] == "site_checked" and body["done"] == 1 and body["closed"] is None
    assert [s["key"] for s in body["steps"] if s["current"]] == ["site_checked"]
    action = body["next_action"]
    assert action["action"] == "verify"
    assert action["href"] == f"/verification?business={lead['id']}&review=1"
    assert body["crm_status"] == "NEW"


def test_reading_the_progress_changes_nothing(client):
    lead = ready_lead(client)
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    publish(client, demo["id"])
    outreach(client, lead["id"], "SENT")
    before = snapshot(lead["id"])
    for _ in range(3):
        progress(client, lead["id"])
    assert snapshot(lead["id"]) == before
    assert before[0] == "NEW"  # an outgoing message alone does not set a status here


def test_unknown_lead_is_404(client):
    response = client.get("/api/crm/leads/999/progress")
    assert response.status_code == 404 and error_code(response) == "not_found"


def test_site_step_uses_the_stored_decision(client):
    lead = ready_lead(client)
    manual = client.post(f"/api/verification/businesses/{lead['id']}/manual",
                         json={"decision": "NO_WEBSITE"})
    assert manual.status_code == 200, manual.text
    site = steps(progress(client, lead["id"]))["site_checked"]
    assert site["state"] == "done" and site["evidence"] == "Без сайту (вручну)"
    with get_session_factory()() as db:
        db.get(Business, lead["id"]).website_status = "UNCERTAIN"
        db.commit()
    site = steps(progress(client, lead["id"]))["site_checked"]
    assert site["state"] == "not_confirmed" and "Невизначено" in site["evidence"]


def test_outgoing_only_is_not_a_contact_but_an_answer_is(client):
    lead = ready_lead(client)
    outreach(client, lead["id"], "SENT", days_ago=2)
    outreach(client, lead["id"], "NO_ANSWER", days_ago=1, channel="PHONE")
    contacted = steps(progress(client, lead["id"]))["contacted"]
    assert contacted["state"] == "not_confirmed"
    assert contacted["evidence"].startswith("Спроб контакту: 2")
    outreach(client, lead["id"], "REPLIED", direction="INBOUND")
    contacted = steps(progress(client, lead["id"]))["contacted"]
    assert contacted["state"] == "done" and contacted["evidence"].startswith("Клієнт відповів")


def test_created_demo_is_not_a_sent_demo(client):
    lead = ready_lead(client)
    create_demo(client, lead["id"])
    body = progress(client, lead["id"])
    assert states(body)["demo_created"] == "done"
    sent = steps(body)["demo_sent"]
    assert sent["state"] == "not_confirmed"
    assert sent["evidence"] == "Демо створене, але не опубліковане й не надіслане"
    action = body["next_action"]
    assert action["action"] in ("verify", "connect", "publish_demo", "send_demo")


def test_contact_after_publication_is_only_probable(client):
    lead = ready_lead(client)
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    publish(client, demo["id"])
    assert steps(progress(client, lead["id"]))["demo_sent"]["state"] == "not_confirmed"
    outreach(client, lead["id"], "SENT")
    sent = steps(progress(client, lead["id"]))["demo_sent"]
    assert sent["state"] == "probable" and sent["state_label"] == "Ймовірно надіслано"
    assert "посилання в тексті немає" in sent["evidence"]


def test_link_in_an_outgoing_message_confirms_the_sent_demo(client):
    lead = ready_lead(client)
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    url = publish(client, demo["id"])["url"]
    message(client, lead["id"], f"Добрий день! Ось демо вашого сайту: {url}")
    body = progress(client, lead["id"])
    sent = steps(body)["demo_sent"]
    assert sent["state"] == "done" and sent["evidence"].startswith("Посилання на демо надіслано")
    # a sent message is still not an answer
    assert steps(body)["contacted"]["state"] == "not_confirmed"
    assert body["current"] == "proposal" and body["next_action"]["action"] == "proposal_new"
    assert body["next_action"]["href"] == f"/proposals?business_id={lead['id']}"


def test_link_of_another_lead_does_not_count(client):
    lead = ready_lead(client)
    other = create_business(client, "Інша кав'ярня", phone="+380501110000")
    set_tunnel(client)
    create_demo(client, lead["id"])
    other_url = publish(client, create_demo(client, other["id"])["id"])["url"]
    message(client, lead["id"], f"Подивіться: {other_url}", days_ago=1)
    assert steps(progress(client, lead["id"]))["demo_sent"]["state"] == "not_confirmed"


def test_sent_proposal_and_won_deal(client):
    lead = ready_lead(client)
    set_status(client, lead["id"], "CONTACTED")
    draft = patch(client, proposal(client, lead["id"]), items=[ITEM])
    body = progress(client, lead["id"])
    assert steps(body)["proposal"]["state"] == "done"
    assert steps(body)["proposal"]["evidence"].startswith(draft["number"])
    sent = status(client, draft, "SENT")
    assert sent.status_code == 200, sent.text
    body = progress(client, lead["id"])
    assert body["current"] == "deal_closed" and body["next_action"]["proposal_id"] == draft["id"]
    accepted = status(client, sent.json(), "ACCEPTED")
    assert accepted.status_code == 200, accepted.text
    body = progress(client, lead["id"])
    deal = steps(body)["deal_closed"]
    assert deal["state"] == "done" and body["closed"] == "won"
    assert body["next_action"] is None or body["next_action"]["action"] == "none"


def test_do_not_contact_and_rejected_close_the_deal_as_lost(client):
    lead = create_lead(client, "Студія Тест")
    set_status(client, lead["id"], "DO_NOT_CONTACT")
    body = progress(client, lead["id"])
    assert steps(body)["deal_closed"]["state"] == "lost" and body["closed"] == "dnc"
    assert steps(body)["deal_closed"]["state_label"] == "Не контактувати"
    assert body["next_action"] is None or body["next_action"]["href"] is None
    other = create_lead(client, "Студія Друга")
    set_status(client, other["id"], "REJECTED")
    body = progress(client, other["id"])
    assert steps(body)["deal_closed"]["state"] == "lost" and body["closed"] == "lost"
    # the status stays the person's choice
    assert body["crm_status"] == "REJECTED"


def test_found_by_a_search_names_the_search(client):
    from app.workers import queue
    from tests.verification_jobs_data import add_business

    with get_session_factory()() as db:
        job = queue.create_job(db, job_type="DISCOVERY", payload={}, title="Кав'ярні Львова")
        business = add_business(db, job_id=job.id)
        job_id, business_id = job.id, business.id
    found = steps(progress(client, business_id))["found"]
    assert found["state"] == "done"
    assert found["evidence"] == f"Знайдено пошуком #{job_id} «Кав'ярні Львова»"


def test_progress_does_not_break_the_card_and_queue(client):
    lead = ready_lead(client)
    card = client.get(f"/api/crm/leads/{lead['id']}")
    assert card.status_code == 200 and card.json()["crm_status"] == "NEW"
    page = client.get(f"/leads/{lead['id']}")
    assert page.status_code == 200
    assert 'id="lc-progress"' in page.text and "lead-progress.js" in page.text
