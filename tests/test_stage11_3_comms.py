"""Stage 11.3: interaction channel / direction / outcome, templates with variables,
deep links (nothing is sent), one-click outreach log, DNC, arguments, brief, profile."""
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from app.models.mixins import utcnow
from app.schemas.crm import ContactOut
from app.services.comms import links, variables
from tests.crm_data import create_lead, error_code, iso, set_status

PROFILE = {"name": "Олена", "company": "Studio Web", "phone": "+380 50 321 54 76",
           "email": "olena@studio.example", "signature": "Олена, Studio Web"}


def contact(kind, value, id=1, primary=True) -> ContactOut:
    return ContactOut(id=id, type=kind, value=value, value_raw=value, source="manual",
                      is_primary=primary)


def category_id(client, slug):
    rows = client.get("/api/categories").json()
    items = rows["items"] if isinstance(rows, dict) else rows
    return next(row["id"] for row in items if row["slug"] == slug)


def template(client, **fields) -> dict:
    body = {"name": "Тест", "channel": "ANY", "body": "Добрий день, {{name}}!", **fields}
    response = client.post("/api/comms/templates", json=body)
    assert response.status_code == 201, response.text
    return response.json()


# ---------- variables and links (pure) ----------

def test_variables_render_marks_missing_values_and_never_guesses():
    text, preview, missing = variables.render(
        "Привіт, {{ name }} з {{city}}! {{my_name}}", {"name": "Кава", "city": None})
    assert [m.key for m in missing] == ["city", "my_name"]
    assert "⟨Місто⟩" in preview and "⟨Ваше ім'я⟩" in preview and "Кава" in preview
    assert variables.errors("{{unknown}} {{name}}")[0].startswith("Невідомі змінні: {{unknown}}")
    assert variables.errors("Привіт {{name}") and variables.errors("{{}}")
    assert variables.errors("Привіт, {{name}}! {{my_signature}}") == []
    assert variables.used("{{name}} {{city}} {{name}}") == ["name", "city"]


def test_links_are_built_only_from_normalized_contacts():
    phone = contact("PHONE", "+380671234567")
    got = {item.channel: item for item in links.links_for([phone], None, "Привіт & ok?")}
    assert got["PHONE"].href == "tel:+380671234567"
    assert got["VIBER"].href == "viber://chat?number=%2B380671234567"
    assert not got["VIBER"].prefilled
    wa = urlsplit(got["WHATSAPP"].href)
    assert wa.netloc == "wa.me" and wa.path == "/380671234567"
    assert parse_qs(wa.query)["text"] == ["Привіт & ok?"] and got["WHATSAPP"].prefilled
    assert got["TELEGRAM"].href == "https://t.me/+380671234567"
    assert got["SMS"].href.startswith("sms:+380671234567?body=")
    assert got["PHONE"].label == "Телефон · +380 67 123 45 67"

    tg = links.links_for([contact("TELEGRAM", "https://t.me/kava_lviv")], "TELEGRAM")
    assert tg[0].href == "https://t.me/kava_lviv" and tg[0].label == "Telegram · @kava_lviv"
    ig = links.links_for([contact("INSTAGRAM", "https://www.instagram.com/kava.lviv")])
    assert ig[0].href == "https://ig.me/m/kava.lviv"
    mail = links.links_for([contact("EMAIL", "hi@kava.ua")], "EMAIL", "Текст", "Тема ?&")
    query = parse_qs(urlsplit(mail[0].href).query)
    assert query == {"subject": ["Тема ?&"], "body": ["Текст"]} and mail[0].prefilled
    # a value that is not a normalized phone / handle opens nothing
    assert links.links_for([contact("PHONE", "javascript:alert(1)")]) == []
    assert links.links_for([contact("TELEGRAM", "https://evil.example/x")]) == []
    long_text = "x" * (links.MAX_PREFILL + 1)
    wa_long = links.links_for([phone], "WHATSAPP", long_text)[0]
    assert "text=" not in wa_long.href and not wa_long.prefilled
    assert all(item.href.startswith(links.ALLOWED_SCHEMES)
               for item in links.links_for([phone], None, "t"))


# ---------- interactions: new fields ----------

def test_interaction_channel_direction_outcome_and_dnc(client):
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    response = client.post(f"/api/crm/leads/{lead['id']}/interactions", json={
        "kind": "CALL", "text": "Дзвінок", "channel": "PHONE", "direction": "OUTBOUND",
        "outcome": "NO_ANSWER"})
    assert response.status_code == 201, response.text
    item = response.json()
    assert (item["channel"], item["direction"], item["outcome"]) == \
        ("PHONE", "OUTBOUND", "NO_ANSWER")
    old = client.post(f"/api/crm/leads/{lead['id']}/interactions",
                      json={"kind": "NOTE", "text": "Нотатка"}).json()
    assert old["channel"] is None and old["outcome"] is None
    listed = client.get(f"/api/crm/leads/{lead['id']}/interactions").json()
    assert [i["outcome"] for i in listed] == ["NO_ANSWER", None]
    detail = client.get(f"/api/crm/leads/{lead['id']}").json()
    assert detail["interactions"][0]["channel"] == "PHONE"

    changed = client.patch(f"/api/crm/interactions/{item['id']}",
                           json={"outcome": "CALLBACK", "channel": None}).json()
    assert changed["outcome"] == "CALLBACK" and changed["channel"] is None
    assert changed["direction"] == "OUTBOUND" and changed["text"] == "Дзвінок"

    set_status(client, lead["id"], "DO_NOT_CONTACT")
    refused = client.post(f"/api/crm/leads/{lead['id']}/interactions", json={
        "kind": "MESSAGE", "text": "Ще раз", "direction": "OUTBOUND"})
    assert refused.status_code == 409 and error_code(refused) == "do_not_contact"
    # an incoming reply and a plain note are still recorded (1.2 behaviour)
    assert client.post(f"/api/crm/leads/{lead['id']}/interactions", json={
        "kind": "CLIENT_REPLY", "text": "Відповідь", "direction": "INBOUND"}).status_code == 201
    assert client.post(f"/api/crm/leads/{lead['id']}/interactions",
                       json={"kind": "NOTE", "text": "ok"}).status_code == 201
    bad = client.post(f"/api/crm/leads/{lead['id']}/interactions",
                      json={"kind": "NOTE", "text": "x", "outcome": "MAYBE"})
    assert bad.status_code == 422


# ---------- templates ----------

def test_seeded_templates_and_arguments_exist(client):
    names = [t["name"] for t in client.get("/api/comms/templates").json()]
    assert "Знайомство: немає сайту" in names and "Скрипт дзвінка: перший контакт" in names
    cafe = category_id(client, "cafe")
    items = client.get("/api/comms/arguments", params={"category_id": cafe}).json()
    assert items[0]["category_id"] == cafe  # the niche first
    assert any(i["category_id"] is None and i["kind"] == "OBJECTION" for i in items)
    only = client.get("/api/comms/arguments",
                      params={"category_id": cafe, "only_category": True}).json()
    assert only and all(i["category_id"] == cafe for i in only)


def test_template_validation_and_channel_filter(client):
    bad = client.post("/api/comms/templates",
                      json={"name": "x", "channel": "ANY", "body": "Привіт {{nmae}}"})
    assert bad.status_code == 422 and "{{nmae}}" in bad.json()["error"]["message"]
    braces = client.post("/api/comms/templates",
                         json={"name": "x", "channel": "ANY", "body": "Привіт {{name}"})
    assert braces.status_code == 422
    subject = client.post("/api/comms/templates", json={
        "name": "x", "channel": "VIBER", "subject": "Тема", "body": "Текст"})
    assert subject.status_code == 422
    assert client.post("/api/comms/templates",
                       json={"name": " ", "channel": "ANY", "body": "x"}).status_code == 422

    viber = template(client, name="Viber", channel="VIBER")
    script = template(client, name="Скрипт", channel="PHONE")
    for_viber = {t["id"] for t in client.get("/api/comms/templates",
                                             params={"channel": "VIBER"}).json()}
    assert viber["id"] in for_viber and script["id"] not in for_viber
    assert any(t["channel"] == "ANY" for t in client.get(
        "/api/comms/templates", params={"channel": "VIBER"}).json())
    for_phone = client.get("/api/comms/templates", params={"channel": "PHONE"}).json()
    assert {t["channel"] for t in for_phone} == {"PHONE"}

    changed = client.patch(f"/api/comms/templates/{viber['id']}",
                           json={"body": "{{name}} у {{city}}", "is_active": False}).json()
    assert changed["variables"] == ["name", "city"] and changed["is_active"] is False
    assert client.patch(f"/api/comms/templates/{viber['id']}",
                        json={"body": "{{oops}}"}).status_code == 422
    assert client.delete(f"/api/comms/templates/{viber['id']}").status_code == 204
    assert client.patch(f"/api/comms/templates/{viber['id']}",
                        json={"name": "y"}).status_code == 404

    check = client.post("/api/comms/templates/check",
                        json={"body": "{{name}}: {{demo_link}} {{bad}}"}).json()
    assert check["valid"] is False and check["sample"] is True
    assert "Кава на Ринку" in check["preview"]


def test_compose_requires_every_value_and_builds_links(client):
    lead = create_lead(client, "Кава", phone="050 321 54 76", email="hi@kava.ua")
    first = next(t for t in client.get("/api/comms/templates").json()
                 if t["name"] == "Знайомство: немає сайту")
    url = f"/api/crm/leads/{lead['id']}/compose"
    out = client.get(url, params={"channel": "WHATSAPP", "template_id": first["id"]}).json()
    assert out["ready"] is False and out["text"] is None and out["links"] == []
    assert {m["key"] for m in out["missing"]} == {"my_name", "my_company", "city"}
    assert "⟨Місто⟩" in out["preview"]
    assert any(t["id"] == first["id"] for t in out["templates"])
    assert out["channels"][:2] == ["PHONE", "VIBER"] and "EMAIL" in out["channels"]

    assert client.put("/api/comms/profile", json=PROFILE).status_code == 200
    client.patch(f"/api/crm/leads/{lead['id']}", json={"city_name": "Львів"})
    out = client.get(url, params={"channel": "WHATSAPP", "template_id": first["id"]}).json()
    assert out["ready"] is True and out["missing"] == []
    assert out["text"].startswith("Добрий день! Мене звати Олена, я з Studio Web.")
    assert "Львів" in out["text"]
    href = out["links"][0]["href"]
    assert href.startswith("https://wa.me/380503215476?text=")
    assert parse_qs(urlsplit(href).query)["text"] == [out["text"]]

    call = client.get(url, params={"channel": "PHONE"}).json()
    assert [link["href"] for link in call["links"]] == ["tel:+380503215476"]
    wrong = client.get(url, params={"channel": "PHONE", "template_id": first["id"]})
    assert wrong.status_code == 422
    letter = next(t for t in client.get("/api/comms/templates").json()
                  if t["channel"] == "EMAIL")
    mail = client.get(url, params={"channel": "EMAIL", "template_id": letter["id"]}).json()
    assert mail["subject"] == "Сайт для Кава"
    assert mail["links"][0]["href"].startswith("mailto:hi@kava.ua?subject=")

    demo = template(client, body="Демо: {{demo_link}}")
    no_demo = client.get(url, params={"channel": "VIBER", "template_id": demo["id"]}).json()
    assert no_demo["ready"] is False and no_demo["missing"][0]["key"] == "demo_link"

    set_status(client, lead["id"], "DO_NOT_CONTACT")
    blocked = client.get(url, params={"channel": "VIBER"})
    assert blocked.status_code == 409 and error_code(blocked) == "do_not_contact"


# ---------- one-click outreach ----------

def test_outreach_logs_in_one_click_and_changes_status_only_when_asked(client):
    lead = create_lead(client, "Кава", phone="050 321 54 76", city_name="Львів")
    url = f"/api/crm/leads/{lead['id']}/outreach"
    contact_id = client.get(f"/api/crm/leads/{lead['id']}").json()["contacts"][0]["id"]
    out = client.post(url, json={"channel": "PHONE", "outcome": "NO_ANSWER",
                                 "contact_id": contact_id})
    assert out.status_code == 201, out.text
    body = out.json()
    assert body["interaction"]["kind"] == "CALL"
    assert body["interaction"]["text"] == "Телефон · +380 50 321 54 76: не відповіли"
    assert body["crm_status"] == "NEW" and body["status_changed"] is False

    due = utcnow() + timedelta(days=1)
    out = client.post(url, json={"channel": "VIBER", "outcome": "SENT", "text": "Привіт!",
                                 "crm_status": "CONTACTED", "expected_crm_status": "NEW",
                                 "reminder_due_at": iso(due)}).json()
    assert out["status_changed"] is True and out["crm_status"] == "CONTACTED"
    assert out["interaction"]["text"] == "Viber: надіслано\n\nПривіт!"
    assert out["interaction"]["kind"] == "MESSAGE"
    assert out["reminder"]["text"] == "Зв'язатися ще раз (Viber)"
    stale = client.post(url, json={"channel": "VIBER", "outcome": "SENT",
                                   "expected_crm_status": "NEW"})
    assert stale.status_code == 409 and error_code(stale) == "stale_value"

    reply = client.post(url, json={"channel": "VIBER", "direction": "INBOUND",
                                   "outcome": "INTERESTED", "crm_status": "INTERESTED"}).json()
    assert reply["interaction"]["kind"] == "CLIENT_REPLY" and reply["crm_status"] == "INTERESTED"
    assert client.post(url, json={"channel": "VIBER", "direction": "INBOUND",
                                  "outcome": "SENT"}).status_code == 422
    assert client.post(url, json={"channel": "VIBER", "outcome": "REPLIED"}).status_code == 422
    assert client.post(url, json={"channel": "VIBER", "outcome": "SENT",
                                  "contact_id": 99999}).status_code == 422

    # "asked not to be contacted" sets DNC, closes reminders and blocks further outreach
    dnc = client.post(url, json={"channel": "PHONE", "direction": "INBOUND",
                                 "outcome": "DO_NOT_CONTACT"}).json()
    assert dnc["crm_status"] == "DO_NOT_CONTACT" and dnc["status_changed"] is True
    card = client.get(f"/api/crm/leads/{lead['id']}").json()
    assert card["crm_status"] == "DO_NOT_CONTACT"
    assert all(r["is_done"] for r in card["reminders"])
    blocked = client.post(url, json={"channel": "PHONE", "outcome": "NO_ANSWER"})
    assert blocked.status_code == 409 and error_code(blocked) == "do_not_contact"
    assert client.post(url, json={"channel": "EMAIL", "direction": "INBOUND",
                                  "outcome": "REPLIED"}).status_code == 201
    with_reminder = client.post(url, json={"channel": "EMAIL", "direction": "INBOUND",
                                           "outcome": "REPLIED", "reminder_due_at": iso(due)})
    assert with_reminder.status_code == 409
    outcomes = [i["outcome"] for i in client.get(
        f"/api/crm/leads/{lead['id']}/interactions").json()]
    assert outcomes == ["NO_ANSWER", "SENT", "INTERESTED", "DO_NOT_CONTACT", "REPLIED"]


def test_outreach_with_a_template_renders_on_the_server(client):
    lead = create_lead(client, "Кава", phone="050 321 54 76")
    url = f"/api/crm/leads/{lead['id']}/outreach"
    tpl = template(client, name="Привіт", body="Добрий день, {{name}} ({{city}})")
    missing = client.post(url, json={"channel": "VIBER", "outcome": "SENT",
                                     "template_id": tpl["id"]})
    assert missing.status_code == 422 and error_code(missing) == "template_missing_values"
    assert missing.json()["error"]["details"]["missing"][0]["key"] == "city"
    client.patch(f"/api/crm/leads/{lead['id']}", json={"city_name": "Львів"})
    ok = client.post(url, json={"channel": "VIBER", "outcome": "SENT",
                                "template_id": tpl["id"]}).json()
    assert ok["interaction"]["text"].endswith("Добрий день, Кава (Львів)")
    assert "(шаблон «Привіт»)" in ok["interaction"]["text"]
    used = next(t for t in client.get("/api/comms/templates").json() if t["id"] == tpl["id"])
    assert used["usage_count"] == 1 and used["last_used_at"]
    script = template(client, name="Скрипт", channel="PHONE", body="Скрипт {{name}}")
    assert client.post(url, json={"channel": "VIBER", "outcome": "SENT",
                                  "template_id": script["id"]}).status_code == 422


# ---------- brief ----------

def test_brief_summarises_the_card_and_follows_dnc(client):
    cafe = category_id(client, "cafe")
    lead = create_lead(client, "Кава", phone="050 321 54 76", category_id=cafe,
                       city_name="Львів")
    url = f"/api/crm/leads/{lead['id']}/brief"
    brief = client.get(url).json()
    assert brief["recommended_channel"] == "PHONE"
    assert "Сайт ще не перевірено — перевір перед контактом" in brief["talking_points"]
    assert "Це буде перший контакт" in brief["talking_points"]
    assert brief["arguments"][0]["category_id"] == cafe and brief["objections"]
    assert brief["text"].startswith("Бриф: Кава\nКафе · Львів")

    outreach = f"/api/crm/leads/{lead['id']}/outreach"
    for _ in range(3):
        client.post(outreach, json={"channel": "PHONE", "outcome": "NO_ANSWER"})
    brief = client.get(url).json()
    assert brief["attempts_without_answer"] == 3
    assert brief["recommended_channel"] == "VIBER"
    assert any("3 спроби без відповіді" in w for w in brief["warnings"])
    client.post(outreach, json={"channel": "TELEGRAM", "direction": "INBOUND",
                                "outcome": "REPLIED"})
    brief = client.get(url).json()
    assert brief["attempts_without_answer"] == 0 and brief["recommended_channel"] == "TELEGRAM"
    assert brief["last_interactions"][0]["outcome_label"] == "Відповіли"

    set_status(client, lead["id"], "DO_NOT_CONTACT")
    brief = client.get(url).json()
    assert brief["do_not_contact"] is True and brief["channels"] == []
    assert brief["recommended_channel"] is None
    assert brief["warnings"][0].startswith("Бізнес просив не контактувати")


# ---------- profile, arguments ----------

def test_profile_is_validated_and_stored(client):
    assert client.get("/api/comms/profile").json()["name"] == ""
    saved = client.put("/api/comms/profile", json={**PROFILE, "website": "studio.example"})
    assert saved.status_code == 200 and saved.json()["website"] == "https://studio.example"
    assert client.get("/api/comms/profile").json()["company"] == "Studio Web"
    assert client.put("/api/comms/profile", json={"email": "nope"}).status_code == 422
    assert client.put("/api/comms/profile", json={"name": "x" * 121}).status_code == 422


def test_arguments_crud(client):
    cafe = category_id(client, "cafe")
    created = client.post("/api/comms/arguments", json={
        "kind": "OBJECTION", "category_id": cafe, "title": "Дорого", "body": "Відповідь"})
    assert created.status_code == 201
    item = created.json()
    assert item["category_name"] == "Кафе"
    changed = client.patch(f"/api/comms/arguments/{item['id']}",
                           json={"category_id": None, "title": "Задорого"}).json()
    assert changed["category_id"] is None and changed["title"] == "Задорого"
    assert client.post("/api/comms/arguments", json={
        "title": "x", "body": "y", "category_id": 99999}).status_code == 422
    assert client.delete(f"/api/comms/arguments/{item['id']}").status_code == 204
    assert client.delete(f"/api/comms/arguments/{item['id']}").status_code == 404


@pytest.mark.parametrize("path, h1", [("/settings/profile", "Мої дані"),  # UX sandbox: was «Профіль»
                                      ("/settings/templates", "Шаблони повідомлень"),
                                      ("/settings/arguments", "Аргументи продажу")])
def test_settings_pages(client, path, h1):
    page = client.get(path)
    assert page.status_code == 200 and f"<h1>{h1}</h1>" in page.text
    assert page.text.count('aria-current="page"') == 1


def test_brief_recommends_an_untried_channel_after_mixed_attempts(client):
    lead = create_lead(client, "Мікс", phone="050 321 54 77")
    outreach = f"/api/crm/leads/{lead['id']}/outreach"
    client.post(outreach, json={"channel": "PHONE", "outcome": "NO_ANSWER"})
    client.post(outreach, json={"channel": "VIBER", "outcome": "SENT"})
    brief = client.get(f"/api/crm/leads/{lead['id']}/brief").json()
    assert brief["attempts_without_answer"] == 2
    assert brief["recommended_channel"] not in ("PHONE", "VIBER")
    assert "востаннє — Viber" in brief["recommended_reason"]
