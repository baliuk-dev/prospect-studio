"""Stage 11.5: service catalog, deals, commercial proposals (numbers, totals, statuses,
CRM effects, "do not contact", revisions, expiry, print page) and demos for many leads."""
from datetime import timedelta

from sqlalchemy import text

from app.database.session import get_session_factory
from app.services.sales.common import local_today
from tests.crm_data import create_lead, error_code, set_status

NBSP = "\u00a0"


def sql(statement: str, **params) -> None:
    with get_session_factory()() as db:
        db.execute(text(statement), params)
        db.commit()


def services(client) -> dict:
    return {s["name"]: s for s in client.get("/api/services").json()}


def proposal(client, lead_id, **fields) -> dict:
    response = client.post("/api/proposals", json={"business_id": lead_id, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def patch(client, item, **fields) -> dict:
    response = client.patch(f"/api/proposals/{item['id']}",
                            json={"revision": item["revision"], **fields})
    assert response.status_code == 200, response.text
    return response.json()


def status(client, item, value, **fields):
    return client.post(f"/api/proposals/{item['id']}/status", json={"status": value, **fields})


def lead(client, lead_id) -> dict:
    return client.get(f"/api/crm/leads/{lead_id}").json()


def summaries(client, lead_id) -> list[str]:
    return [a["summary"] for a in lead(client, lead_id)["activity"]]


ITEM = {"name": "Сайт", "quantity_milli": 1000, "unit_price_minor": 1000000}


# ---------- catalog and settings ----------

def test_catalog_examples_and_crud(client):
    found = services(client)
    assert len(found) == 5
    assert found["Сайт-візитка"]["kind"] == "PACKAGE"
    assert found["Сайт-візитка"]["price_label"] == f"8{NBSP}000,00{NBSP}грн"
    assert found["Підтримка сайту"]["price_label"].endswith("/ міс.")
    assert found["Домен .com.ua на рік"]["kind"] == "EXTRA"

    created = client.post("/api/services", json={
        "kind": "PACKAGE", "name": "  Лендінг  ", "price_minor": 500000, "currency": "USD",
        "includes": ["Одна сторінка", "  ", "Форма заявки"]})
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "Лендінг" and body["includes"] == ["Одна сторінка", "Форма заявки"]
    assert body["price_label"] == f"5{NBSP}000,00{NBSP}$"
    changed = client.patch(f"/api/services/{body['id']}", json={"kind": "SERVICE",
                                                                 "is_active": False}).json()
    assert changed["includes"] == [] and changed["is_active"] is False
    assert len(client.get("/api/services?active=true").json()) == 5
    assert client.post("/api/services", json={"name": " "}).status_code == 422
    assert client.post("/api/services", json={"name": "x", "price_minor": -1}).status_code == 422
    assert client.delete(f"/api/services/{body['id']}").status_code == 204
    assert client.get(f"/api/services/{body['id']}").status_code == 404


def test_sales_settings_validate_rates(client):
    saved = client.put("/api/sales/settings", json={"rates": {"USD": "41,25", "EUR": ""},
                                                    "validity_days": 10})
    assert saved.status_code == 200, saved.text
    assert saved.json()["rates"] == {"USD": "41.25", "EUR": ""}
    assert client.get("/api/sales/settings").json()["validity_days"] == 10
    assert client.put("/api/sales/settings", json={"rates": {"USD": "abc"}}).status_code == 422
    assert client.put("/api/sales/settings", json={"rates": {"USD": "-1"}}).status_code == 422


# ---------- proposals ----------

def test_proposal_from_catalog_numbers_totals_and_deal(client):
    found = services(client)
    lead_id = create_lead(client, "Кав'ярня Тест")["id"]
    first = proposal(client, lead_id, service_ids=[found["Сайт-візитка"]["id"],
                                                   found["Домен .com.ua на рік"]["id"],
                                                   found["Підтримка сайту"]["id"]])
    year = local_today().year
    assert first["number"] == f"КП-{year}-0001"
    assert first["status"] == "DRAFT" and first["editable"] is True
    assert [i["kind"] for i in first["items"]] == ["SERVICE", "EXTRA", "SERVICE"]
    assert "• Адаптація під телефон" in first["items"][0]["description"]
    totals = first["totals"]
    assert (totals["subtotal_minor"], totals["extras_minor"], totals["total_minor"]) == \
        (800000, 45000, 845000)
    assert totals["monthly_minor"] == 80000
    assert totals["total_in_words"] == "Вісім тисяч чотириста п'ятдесят гривень 00 копійок"
    assert first["valid_until"] == (local_today() + timedelta(days=14)).isoformat()
    # A deal "Proposal" was created; the lead's CRM status does not change for a draft.
    assert first["deal"]["stage"] == "PROPOSAL" and first["deal"]["amount_minor"] == 845000
    assert lead(client, lead_id)["crm_status"] == "NEW"
    assert f"Створено комерційну пропозицію КП-{year}-0001" in summaries(client, lead_id)

    second = proposal(client, lead_id, items=[ITEM])
    assert second["number"] == f"КП-{year}-0002"
    assert second["deal"]["id"] == first["deal"]["id"]  # the open deal is reused
    listed = client.get("/api/proposals?q=0002").json()
    assert [p["number"] for p in listed["items"]] == [second["number"]]
    assert client.get("/api/proposals").json()["counts"]["DRAFT"] == 2
    assert client.post("/api/proposals", json={"business_id": 999}).status_code == 404
    assert client.post("/api/proposals", json={"business_id": lead_id,
                                                "service_ids": [999]}).status_code == 422


def test_edit_needs_the_revision_and_recomputes(client):
    lead_id = create_lead(client, "Перукарня Тест")["id"]
    item = proposal(client, lead_id, items=[ITEM])
    updated = patch(client, item, discount_kind="PERCENT", discount_value=1000,
                    tax_mode="ADDED", tax_rate_bp=2000, items=[
                        {**ITEM, "quantity_milli": 1500, "discount_bp": 500},
                        {"kind": "EXTRA", "name": "Хостинг", "unit_price_minor": 120000}])
    # 1.5 × 10 000 = 15 000, −5 % = 14 250; −10 % = 12 825; + 1 200 = 14 025; + 20 % tax.
    totals = updated["totals"]
    assert totals["subtotal_minor"] == 1425000 and totals["discount_minor"] == 142500
    assert totals["tax_minor"] == 280500 and totals["total_minor"] == 1683000
    assert updated["revision"] == item["revision"] + 1
    assert updated["deal"]["amount_minor"] == 1683000
    stale = client.patch(f"/api/proposals/{item['id']}", json={"revision": item["revision"],
                                                                "title": "Інша"})
    assert stale.status_code == 409 and error_code(stale) == "stale_revision"
    bad = client.patch(f"/api/proposals/{item['id']}", json={
        "revision": updated["revision"], "valid_until": "2000-01-01"})
    assert bad.status_code == 422
    assert client.get(f"/api/proposals/{item['id']}").json()["revision"] == updated["revision"]


def test_send_accept_moves_deal_and_crm_forward(client):
    lead_id = create_lead(client, "Студія Тест")["id"]
    set_status(client, lead_id, "CONTACTED")
    empty = proposal(client, lead_id)
    assert status(client, empty, "SENT").status_code == 422  # no lines yet
    item = patch(client, empty, items=[ITEM])
    sent = status(client, item, "SENT", expected_status="DRAFT")
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert body["status"] == "SENT" and body["editable"] is False and body["sent_at"]
    assert lead(client, lead_id)["crm_status"] == "NEGOTIATION"
    locked = client.patch(f"/api/proposals/{item['id']}", json={"revision": body["revision"],
                                                                 "title": "x"})
    assert locked.status_code == 409 and error_code(locked) == "proposal_locked"
    stale = status(client, item, "REJECTED", expected_status="DRAFT")
    assert stale.status_code == 409 and error_code(stale) == "stale_status"
    assert client.delete(f"/api/proposals/{item['id']}").status_code == 409

    accepted = status(client, item, "ACCEPTED", note="Підписали").json()
    assert accepted["deal"]["stage"] == "WON" and accepted["deal"]["amount_minor"] == 1000000
    assert accepted["deal"]["closed_at"]
    assert lead(client, lead_id)["crm_status"] == "CLIENT"
    wrong = status(client, item, "SENT")
    assert wrong.status_code == 409 and error_code(wrong) == "invalid_transition"
    assert [h["to_status"] for h in accepted["history"]] == ["ACCEPTED", "SENT", "DRAFT"]
    assert accepted["history"][0]["note"] == "Підписали"
    history = summaries(client, lead_id)
    assert any("«Надіслана» → «Прийнята»" in s for s in history)
    assert any("Угода: етап «Пропозиція» → «Виграна»" in s for s in history)


def test_update_crm_false_keeps_the_lead_status(client):
    lead_id = create_lead(client, "Без CRM")["id"]
    item = proposal(client, lead_id, items=[ITEM])
    status(client, item, "SENT", update_crm=False)
    assert lead(client, lead_id)["crm_status"] == "NEW"
    assert client.get(f"/api/proposals/{item['id']}").json()["deal"]["stage"] == "PROPOSAL"


def test_do_not_contact_blocks_creating_and_sending(client):
    lead_id = create_lead(client, "Не турбувати")["id"]
    item = proposal(client, lead_id, items=[ITEM])
    set_status(client, lead_id, "DO_NOT_CONTACT")
    blocked = status(client, item, "SENT")
    assert blocked.status_code == 409 and error_code(blocked) == "do_not_contact"
    created = client.post("/api/proposals", json={"business_id": lead_id})
    assert created.status_code == 409 and error_code(created) == "do_not_contact"
    deal = client.post("/api/deals", json={"business_id": lead_id})
    assert deal.status_code == 409
    assert client.post(f"/api/proposals/{item['id']}/duplicate").status_code == 409
    sales = client.get(f"/api/crm/leads/{lead_id}/sales").json()
    assert sales["blocked_reason"] and len(sales["proposals"]) == 1
    # Cancelling is still possible, and the status stays DO_NOT_CONTACT.
    assert status(client, item, "CANCELLED").status_code == 200
    assert lead(client, lead_id)["crm_status"] == "DO_NOT_CONTACT"


def test_sent_proposal_expires_after_valid_until(client):
    lead_id = create_lead(client, "Прострочка")["id"]
    item = proposal(client, lead_id, items=[ITEM])
    status(client, item, "SENT")
    sql("UPDATE proposals SET valid_until = :day WHERE id = :id",
        day=(local_today() - timedelta(days=1)).isoformat(), id=item["id"])
    listed = client.get("/api/proposals?status=EXPIRED").json()
    assert [p["id"] for p in listed["items"]] == [item["id"]]
    body = client.get(f"/api/proposals/{item['id']}").json()
    assert body["history"][0]["actor"] == "system" and body["decided_at"]
    # Sent again: a new "valid until" from today.
    again = status(client, body, "SENT").json()
    assert again["status"] == "SENT" and again["valid_until"] > local_today().isoformat()


def test_currency_conversion_uses_the_rates(client):
    lead_id = create_lead(client, "Валюта")["id"]
    item = proposal(client, lead_id, items=[ITEM], currency="UAH")
    item = patch(client, item, discount_kind="AMOUNT", discount_value=200000)
    missing = client.post(f"/api/proposals/{item['id']}/convert",
                          json={"revision": item["revision"], "currency": "USD"})
    assert missing.status_code == 422
    client.put("/api/sales/settings", json={"rates": {"USD": "40", "EUR": ""}})
    converted = client.post(f"/api/proposals/{item['id']}/convert",
                            json={"revision": item["revision"], "currency": "USD"})
    assert converted.status_code == 200, converted.text
    body = converted.json()
    assert body["currency"] == "USD" and body["items"][0]["unit_price_minor"] == 25000
    assert body["discount_value"] == 5000 and body["totals"]["total_minor"] == 20000
    assert body["totals"]["labels"]["total"] == f"200,00{NBSP}$"
    # A catalog price in hryvnias goes into a dollar proposal at the rate.
    usd = proposal(client, lead_id, currency="USD",
                   service_ids=[services(client)["Сайт-візитка"]["id"]])
    assert usd["items"][0]["unit_price_minor"] == 20000


def test_delete_and_duplicate(client):
    lead_id = create_lead(client, "Копії")["id"]
    item = proposal(client, lead_id, items=[ITEM])
    copy = client.post(f"/api/proposals/{item['id']}/duplicate")
    assert copy.status_code == 201, copy.text
    body = copy.json()
    assert body["number"] != item["number"] and body["status"] == "DRAFT"
    assert body["items"][0]["name"] == "Сайт" and body["history"][0]["note"].startswith("Копія")
    assert client.delete(f"/api/proposals/{body['id']}").status_code == 204
    assert client.get(f"/api/proposals/{body['id']}").status_code == 404


def test_print_page_escapes_and_shows_totals(client):
    lead_id = create_lead(client, "<script>alert(1)</script> Кафе")["id"]
    client.put("/api/comms/profile", json={"name": "Денис", "company": "Веб <b>студія</b>"})
    item = proposal(client, lead_id, items=[{**ITEM, "description": "Рядок 1\n<img src=x>"}])
    page = client.get(f"/proposals/{item['id']}/print")
    assert page.status_code == 200
    html = page.text
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert "<img src=x>" not in html and "Веб &lt;b&gt;студія&lt;/b&gt;" in html
    assert item["number"] in html and "Десять тисяч гривень 00 копійок" in html
    assert "Чернетка" in html  # a draft is marked as such on paper
    assert client.get("/proposals/999999/print").status_code == 404
    for path in ("/proposals", "/proposals/deals", "/proposals/services",
                 f"/proposals/{item['id']}"):
        assert client.get(path).status_code == 200, path


# ---------- deals ----------

def test_deals_stages_crm_and_summary(client):
    lead_id = create_lead(client, "Угода Тест")["id"]
    created = client.post("/api/deals", json={"business_id": lead_id, "amount_minor": 1000000,
                                              "expected_close_on": "2000-01-01"})
    assert created.status_code == 201, created.text
    deal = created.json()
    assert deal["title"] == "Сайт для «Угода Тест»" and deal["stage"] == "NEW"
    assert deal["probability_effective"] == 10 and deal["weighted_minor"] == 100000
    assert deal["is_late"] is True
    stale = client.patch(f"/api/deals/{deal['id']}", json={"stage": "NEGOTIATION",
                                                           "expected_stage": "PROPOSAL"})
    assert stale.status_code == 409 and error_code(stale) == "stale_stage"
    moved = client.patch(f"/api/deals/{deal['id']}", json={
        "stage": "NEGOTIATION", "expected_stage": "NEW", "probability": 75}).json()
    assert moved["weighted_minor"] == 750000
    assert lead(client, lead_id)["crm_status"] == "NEGOTIATION"
    listing = client.get("/api/deals?stage=OPEN").json()
    stage = {s["stage"]: s for s in listing["stages"]}["NEGOTIATION"]
    assert stage["count"] == 1 and stage["amounts"] == {"UAH": 1000000}
    assert stage["weighted"] == {"UAH": 750000}
    lost = client.patch(f"/api/deals/{deal['id']}", json={"stage": "LOST",
                                                          "lost_reason": "Дорого"}).json()
    assert lost["is_open"] is False and lost["closed_at"] and lost["weighted_minor"] == 0
    assert lead(client, lead_id)["crm_status"] == "NEGOTIATION"  # never backwards
    won = client.patch(f"/api/deals/{deal['id']}", json={"stage": "WON"}).json()
    assert won["stage"] == "WON" and lead(client, lead_id)["crm_status"] == "CLIENT"
    assert client.get("/api/deals?q=угода").json()["total"] == 1
    assert client.delete(f"/api/deals/{deal['id']}").status_code == 204
    assert client.get(f"/api/deals/{deal['id']}").status_code == 404


def test_lead_sales_lists_deals_and_proposals(client):
    lead_id = create_lead(client, "Картка Тест")["id"]
    item = proposal(client, lead_id, items=[ITEM])
    sales = client.get(f"/api/crm/leads/{lead_id}/sales").json()
    assert sales["blocked_reason"] is None
    assert [p["number"] for p in sales["proposals"]] == [item["number"]]
    assert sales["deals"][0]["proposals"][0]["number"] == item["number"]
    assert client.get("/api/crm/leads/999/sales").status_code == 404


# ---------- demos for many leads ----------

def test_bulk_demos_skip_dnc_existing_and_missing(client):
    fresh = create_lead(client, "Нова кав'ярня", city_name="Київ")["id"]
    with_demo = create_lead(client, "Вже з демо")["id"]
    dnc = create_lead(client, "Не чіпати")["id"]
    set_status(client, dnc, "DO_NOT_CONTACT")
    made = client.post("/api/demo-studio/demos", json={"business_id": with_demo})
    assert made.status_code == 201, made.text
    response = client.post("/api/demo-studio/bulk", json={
        "business_ids": [fresh, with_demo, dnc, 99999, fresh], "design": "premium_dark"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1 and len(body["demo_ids"]) == 1
    assert (body["skipped_existing"], body["skipped_dnc"], body["skipped_missing"]) == (1, 1, 1)
    demo = client.get(f"/api/demo-studio/demos/{body['demo_ids'][0]}").json()
    assert demo["business_id"] == fresh and demo["design_system"] == "premium_dark"
    assert client.post("/api/demo-studio/bulk", json={"business_ids": []}).status_code == 422
    assert client.post("/api/demo-studio/bulk", json={
        "business_ids": list(range(1, 52))}).status_code == 422
    assert client.post("/api/demo-studio/bulk", json={
        "business_ids": [fresh], "design": "nope"}).status_code == 422


def test_releasing_a_savepoint_does_not_recalculate_scores_yet(db):
    """Regression (11.5): the score hook ran on a SAVEPOINT release and waited 30 s for the
    write lock held by the outer transaction. The ids now wait for the real commit."""
    from app.models import Business
    from app.services.scoring import tracking

    business = Business(name="Тест", name_normalized="тест")
    db.add(business)
    db.commit()
    tracking.mark(db, business.id)
    with db.begin_nested():
        business.address = "вул. Тестова, 1"
    assert business.id in db.info.get(tracking.KEY, set())
    db.commit()
    assert tracking.KEY not in db.info
