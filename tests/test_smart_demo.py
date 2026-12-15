"""Demo Studio 2.0, stage 7: a lead becomes a personal demo in one click (app/services/demo_studio2/smart.py).

Covered: deterministic template rules for every seeded CRM category, custom categories and lead
names (ambiguous -> no guess); the reason; manual choice; data transfer with its origin and
placeholders for what the lead lacks (incomplete profiles); the pinned template id / version /
hash; the demo is a copy (lead changes never reach it); reopening and saving keep it; a second
click never overwrites (409 demo_exists, confirm -> a new demo, the old one byte-identical);
the three released templates and their hashes; old Demo Studio and stage 3 demos unchanged.
Uses the app's REAL template store (read only).
"""
import pytest

from app.database.session import get_session_factory
from app.models import BusinessSource
from app.services.demo_studio2 import library
from app.services.demo_studio2.smart import BY_SLUG, UNSUPPORTED, recommend
from tests.demo_data import create_business, detail, error_code, save

API = "/api/demo-studio"
SMART = f"{API}/library/smart-demos"
RELEASED = {("noir-cinema", "1.0.0"): "47f617afa3cfb19e7db1093b0a11230ead9436378ccb08a6b3bb077423455a56",
            ("noir-cinema", "1.0.1"): "182a7fc0e5336bfa0b367f0da3ed886a12c529f30d732abdf555263adc6cf51a",
            ("noir-cinema", "1.0.2"): "255b6d9d25dd946a3153eceee6ffd91a6b70d4d5c934a19a6f83b6cf59f4f769",
            ("clinic-pure", "1.0.0"): "6db2c9ec230c377d86416b6e102f0530bf4a7f474d1364cb76de2231a4257db5",
            ("aurora-glass", "1.0.0"): "2ed295a011346ebdbf2b51865e4205ecf8ffada6ca887a47c01e532040119a52",
            ("aurora-glass", "1.1.0"): "0e21fb10772b58c4e03df9b3733aadf780a4f2af4d76e6501be8e6a2416c3800"}
TAGS = {"opening_hours": "Mo-Fr 08:00-20:00; Sa-Su 09:00-18:00", "description": "Кава зі спешелті-зерна й домашні сніданки.",
        "cuisine": "coffee_shop;breakfast", "wheelchair": "yes", "outdoor_seating": "yes"}


# ---------- rules (no database) ----------

@pytest.mark.parametrize("slug,name,lead,template,category,rule", [
    ("cafe", "Кафе", "Ранок", "noir-cinema", "cafe", "category"),
    ("restaurant", "Ресторан", "Х", "noir-cinema", "restaurant", "category"),
    ("coffee-shop", "Кав'ярня", "Х", "noir-cinema", "coffee_shop", "category"),
    ("dentist", "Стоматологія", "Х", "clinic-pure", "dentistry", "category"),
    ("medical-center", "Медичний центр", "Х", "clinic-pure", "medical_center", "category"),
    ("it-kompanii", "IT-компанії", "Х", "aurora-glass", "tech_studio", "category_keywords"),
    ("diji", "Діджитал-агенції", "Х", "aurora-glass", "tech_studio", "category_keywords"),
    ("veb", "Веб-студії", "Х", "aurora-glass", "tech_studio", "category_keywords"),
    ("pabs", "Паби та бари", "Х", "noir-cinema", "bar", "category_keywords"),
    ("other-services", "Інші послуги", "Стоматологія «Посмішка»", "clinic-pure", "dentistry", "name_keywords"),
    (None, None, "Ресторан «Дніпро»", "noir-cinema", "restaurant", "name_keywords"),
    (None, None, "Студія розробки «Код»", "aurora-glass", "tech_studio", "name_keywords"),
    # stage 8: beauty salons, spa, cosmetology
    ("beauty-salon", "Салони краси", "Х", "beauty-spa", "beauty_salon", "category"),
    ("kosm", "Косметологія", "Х", "beauty-spa", "beauty_salon", "category_keywords"),
    ("spa", "SPA-салони", "Х", "beauty-spa", "beauty_salon", "category_keywords"),
    ("nails", "Манікюрні студії", "Х", "beauty-spa", "beauty_salon", "category_keywords"),
    ("other-services", "Інші послуги", "Студія краси «Мальва»", "beauty-spa", "beauty_salon", "name_keywords"),
    (None, None, "Масажний кабінет «Релакс»", "beauty-spa", "beauty_salon", "name_keywords"),
    (None, None, "Brow & lash studio", "beauty-spa", "beauty_salon", "name_keywords"),
])
def test_rules_recommend_with_reason(slug, name, lead, template, category, rule):
    result = recommend(slug, name, lead)
    assert (result["template"], result["category"], result["rule"]) == (template, category, rule)
    assert result["reason"] and ("Noir" in result["reason"] or "Clinic" in result["reason"] or "Aurora" in result["reason"] or "Beauty" in result["reason"])


@pytest.mark.parametrize("slug,name,lead", [
    *[(slug, "Категорія", "Кафе «Ранок»") for slug in sorted(UNSUPPORTED)],      # never by name either
    ("vet", "Ветеринарні клініки", "Х"),                 # «клінік», but a vet one
    ("kosm", "Косметологічні клініки", "Х"),
    (None, None, "Кафе «Лікар»"),                        # two templates at once
    (None, None, "Зоокафе «Мурчик»"),
    ("other-services", "Інші послуги", "ФОП Іваненко"),  # nothing to go on
    (None, None, "Італійська піцерія та IT-хаб"),        # «піцер» + «it-» -> ambiguous
    # stage 8
    ("hairdresser", "Перукарні", "Студія краси «Лана»"),  # seeded hairdressers stay manual, even by name
    ("barbershop", "Барбершопи", "Б'юті-барбер"),
    (None, None, "Салон меблів «Дім»"),                   # «салон» alone is not beauty
    (None, None, "SPA-готель «Карпати»"),                 # a spa hotel
    (None, None, "Медичний масаж"),                       # medicine + massage
    (None, None, "Зоосалон краси «Пухнастик»"),           # pet grooming
    (None, "Естетична медицина", "Х"),
    (None, None, "Nail bar «Рожевий»"),                   # «nail» + «bar»: two templates -> no guess
])
def test_rules_never_guess(slug, name, lead):
    result = recommend(slug, name, lead)
    assert result["template"] is None and result["category"] is None
    assert "вручну" in result["reason"]


def test_every_seeded_category_has_a_rule(client):
    slugs = {c["slug"] for c in client.get("/api/categories").json()}
    assert slugs <= set(BY_SLUG) | UNSUPPORTED | {"other-services"}, slugs - set(BY_SLUG) - UNSUPPORTED
    assert set(BY_SLUG) <= slugs


# ---------- helpers ----------

def category_id(client, slug):
    return next(c["id"] for c in client.get("/api/categories").json() if c["slug"] == slug)


def add_osm(business_id, tags):
    with get_session_factory()() as s:
        s.add(BusinessSource(business_id=business_id, source="osm", source_id=f"node/{business_id}", raw={"tags": tags}))
        s.commit()


def full_cafe(client):
    lead = create_business(client, "Кав'ярня «Ранок»", category_id=category_id(client, "cafe"), city_name="Львів",
                           address="вул. Городоцька, 1", instagram="https://instagram.com/ranok.coffee")
    add_osm(lead["id"], TAGS)
    return lead


def spec_of(client, demo_id):
    return detail(client, demo_id)["site_spec"]


# ---------- one click ----------

def test_one_click_cafe_noir_with_transferred_data_and_origins(client):
    lead = full_cafe(client)
    rec = client.get(f"{API}/library/recommendation", params={"business_id": lead["id"]}).json()
    assert rec["template"] == "noir-cinema" and rec["version"] == "1.0.2" and "«Кафе»" in rec["reason"]
    assert {o["id"] for o in rec["options"]} == {"noir-cinema", "clinic-pure", "aurora-glass", "beauty-spa"} and rec["demos_total"] == 0

    r = client.post(SMART, json={"business_id": lead["id"]})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["choice"]["template"] == "noir-cinema" and body["choice"]["rule"] == "category"
    spec = spec_of(client, body["demo"]["id"])
    assert spec["schema_version"] == 2
    assert spec["library"] == {"template": "noir-cinema", "version": "1.0.2", "package_hash": RELEASED[("noir-cinema", "1.0.2")]}
    assert spec["category"] == "cafe"
    b = spec["business"]
    assert (b["name"], b["city"], b["address"], b["category"]) == ("Кав'ярня «Ранок»", "Львів", "вул. Городоцька, 1", "Кафе")
    assert b["phones"] == ["+380671234567"] and b["socials"][0]["url"].endswith("instagram.com/ranok.coffee")
    assert b["hours"][0] == {"days": "Пн–Пт", "time": "08:00–20:00"} and b["hours_source"] == "OpenStreetMap"
    story = next(s for s in spec["sections"] if s["slot"] == "story")
    assert story["content"]["lede"] == TAGS["description"]
    assert story["content"]["facts"] == [{"label": "Кухня", "value": "сніданки"}]
    hero = next(s for s in spec["sections"] if s["slot"] == "hero")
    assert hero["content"]["title"] == "Кав'ярня «Ранок»" and hero["content"]["primary"]["kind"] == "call"
    # nothing invented: no prices, reviews or menu items
    for slot in ("programme", "critics", "reel"):
        assert not next(s for s in spec["sections"] if s["slot"] == slot)["content"].get("items")
    auto = spec["autofill"]
    assert auto["lead_id"] == lead["id"] and len(auto["lead_hash"]) == 64
    paths = {f["path"]: f for f in auto["fields"]}
    assert paths["business.name"]["source"] == "crm" and paths["business.category"]["ref"] == "categories.cafe"
    assert paths["business.phones[0]"]["ref"].startswith("contacts#") and paths["business.hours"] == {
        "path": "business.hours", "source": "osm", "ref": "opening_hours"}
    assert paths["sections.story.facts"]["ref"] == "cuisine"
    assert auto["missing"] == ["email"]
    # the preview is ready: editor preview with placeholders for what is empty
    page = client.post(f"{API}/demos/{body['demo']['id']}/preview", json={"spec": spec})
    html = page.json()["html"]
    assert page.status_code == 200 and 'data-template="noir-cinema@1.0.2"' in html and "Кав&#39;ярня «Ранок»" in html


def test_incomplete_profile_placeholders_not_inventions(client):
    lead = create_business(client, "Стоматологія «Сміла»", phone=None, category_id=category_id(client, "dentist"))
    r = client.post(SMART, json={"business_id": lead["id"]})
    assert r.status_code == 201, r.text
    spec = spec_of(client, r.json()["demo"]["id"])
    assert spec["library"]["template"] == "clinic-pure" and spec["category"] == "dentistry"
    b = spec["business"]
    assert b["phones"] == b["emails"] == b["socials"] == b["hours"] == [] and b["address"] == b["city"] == ""
    assert spec["responsive"]["call_bar"] is False
    assert set(spec["autofill"]["missing"]) == {"місто", "адреса", "телефон", "email", "соцмережі", "години роботи",
                                               "опис", "послуги"}
    for s in spec["sections"]:
        assert not s["content"].get("items") and not s["content"].get("members")
    demo_id = r.json()["demo"]["id"]
    preview = client.post(f"{API}/demos/{demo_id}/preview", json={"spec": spec})
    assert preview.status_code == 200 and "Додайте" in preview.json()["html"]
    share = client.post(f"{API}/demos/{demo_id}/share")
    assert share.status_code == 200, share.text
    public = client.get("/p/" + share.json()["url"].rsplit("/p/", 1)[1])
    assert public.status_code == 200 and "Додайте" not in public.text


def test_services_come_only_from_osm_specialities(client):
    lead = create_business(client, "Клініка «Здоров'я»", category_id=category_id(client, "medical-center"))
    add_osm(lead["id"], {"healthcare:speciality": "cardiology;neurology;unknown_thing"})
    spec = spec_of(client, client.post(SMART, json={"business_id": lead["id"]}).json()["demo"]["id"])
    services = next(s for s in spec["sections"] if s["slot"] == "services")
    assert [i["title"] for i in services["content"]["items"]] == ["Кардіологія", "Неврологія"]
    assert "послуги" not in spec["autofill"]["missing"]


def test_one_click_beauty_salon_gets_beauty_spa_and_only_real_services(client):
    """Stage 8: «Салони краси» -> beauty-spa; services only from OSM beauty=* (unknown values skipped);
    masters, gallery, reviews, prices stay empty (nothing invented)."""
    lead = create_business(client, "Салон «Лаванда»", category_id=category_id(client, "beauty-salon"), city_name="Одеса")
    add_osm(lead["id"], {"shop": "beauty", "beauty": "nails;skin_care;something_else", "opening_hours": "Mo-Su 10:00-20:00"})
    rec = client.get(f"{API}/library/recommendation", params={"business_id": lead["id"]}).json()
    assert (rec["template"], rec["category"], rec["rule"], rec["version"]) == ("beauty-spa", "beauty_salon", "category", "1.0.0")
    assert "Beauty Spa" in rec["reason"] and "салонів краси" in rec["reason"]
    r = client.post(SMART, json={"business_id": lead["id"]})
    assert r.status_code == 201, r.text
    spec = spec_of(client, r.json()["demo"]["id"])
    assert spec["library"]["template"] == "beauty-spa" and spec["category"] == "beauty_salon"
    by_slot = {s["slot"]: s for s in spec["sections"]}
    assert [i["title"] for i in by_slot["services"]["content"]["items"]] == ["Манікюр і педикюр", "Догляд за шкірою"]
    assert {"path": "sections.services.items", "source": "osm", "ref": "beauty"} in spec["autofill"]["fields"]
    assert not by_slot["masters"]["content"].get("members") and not by_slot["gallery"]["content"].get("images")
    assert not by_slot["reviews"]["content"].get("items") and spec["business"]["hours"]


def test_unsupported_category_needs_a_manual_choice(client):
    lead = create_business(client, "Готель «Карпати»", category_id=category_id(client, "hotel"))
    r = client.post(SMART, json={"business_id": lead["id"]})
    assert r.status_code == 422 and error_code(r) == "template_choice_needed"
    assert "вручну" in r.json()["error"]["message"] and len(r.json()["error"]["details"]["options"]) == 4
    assert client.get(f"{API}/demos", params={"business_id": lead["id"]}).json()["total"] == 0
    r = client.post(SMART, json={"business_id": lead["id"], "template": "aurora-glass"})
    assert r.status_code == 201, r.text
    spec = spec_of(client, r.json()["demo"]["id"])
    assert spec["library"]["template"] == "aurora-glass" and spec["library"]["version"] == "1.1.0"
    assert spec["autofill"]["choice"] == {"template": "aurora-glass", "rule": "manual", "reason": "Обрано вручну.",
                                          "suggested": None}


def test_manual_choice_over_a_recommendation(client):
    lead = full_cafe(client)
    r = client.post(SMART, json={"business_id": lead["id"], "template": "clinic-pure"})
    assert r.status_code == 201
    spec = spec_of(client, r.json()["demo"]["id"])
    assert spec["library"]["template"] == "clinic-pure" and spec["category"] == "medical_center"
    assert spec["autofill"]["choice"]["suggested"] == "noir-cinema" and "Noir Cinema" in spec["autofill"]["choice"]["reason"]
    assert client.post(SMART, json={"business_id": lead["id"], "template": "no-such", "confirm_new": True}).status_code == 422


def test_second_click_never_overwrites(client):
    lead = full_cafe(client)
    first = client.post(SMART, json={"business_id": lead["id"]}).json()["demo"]
    before = detail(client, first["id"])
    again = client.post(SMART, json={"business_id": lead["id"]})
    assert again.status_code == 409 and error_code(again) == "demo_exists"
    assert again.json()["error"]["details"]["demos"] == [{"id": first["id"], "title": first["title"]}]
    second = client.post(SMART, json={"business_id": lead["id"], "confirm_new": True})
    assert second.status_code == 201 and second.json()["demo"]["id"] != first["id"]
    after = detail(client, first["id"])
    assert after["site_spec"] == before["site_spec"] and after["revision"] == before["revision"]
    # an old-format demo of the lead counts too
    other = create_business(client, "Ресторан «Ще»", category_id=category_id(client, "restaurant"))
    assert client.post(f"{API}/demos", json={"business_id": other["id"]}).status_code == 201
    assert error_code(client.post(SMART, json={"business_id": other["id"]})) == "demo_exists"


def test_demo_is_a_copy_lead_changes_never_reach_it(client):
    lead = full_cafe(client)
    demo_id = client.post(SMART, json={"business_id": lead["id"]}).json()["demo"]["id"]
    before = detail(client, demo_id)
    assert client.patch(f"/api/crm/leads/{lead['id']}", json={"name": "Нова назва", "address": "інша"}).status_code == 200
    contact = client.get(f"/api/crm/leads/{lead['id']}").json()["contacts"][0]
    assert client.delete(f"/api/crm/contacts/{contact['id']}").status_code == 204
    after = detail(client, demo_id)
    assert after["site_spec"] == before["site_spec"]
    token_page = client.post(f"{API}/demos/{demo_id}/preview", json={"spec": after["site_spec"]}).json()["html"]
    assert "Нова назва" not in token_page and "Кав&#39;ярня «Ранок»" in token_page


def test_reopen_and_save_keep_pin_and_origin(client):
    lead = full_cafe(client)
    demo_id = client.post(SMART, json={"business_id": lead["id"]}).json()["demo"]["id"]
    d = detail(client, demo_id)
    spec = d["site_spec"]
    spec["sections"][0]["content"]["subtitle"] = "Правка в редакторі"
    r = save(client, demo_id, spec, d["revision"])
    assert r.status_code == 200, r.text
    again = detail(client, demo_id)["site_spec"]
    assert again["autofill"] == spec["autofill"] and again["library"] == spec["library"]
    assert again["sections"][0]["content"]["subtitle"] == "Правка в редакторі"
    spec["library"] = {**spec["library"], "version": "1.0.0"}
    assert error_code(save(client, demo_id, spec, detail(client, demo_id)["revision"])) == "template_pinned"


def test_released_templates_and_hashes_untouched(client):
    registry = library.registry()
    for (tid, version), digest in RELEASED.items():
        entry = registry.get_template(tid, version)
        assert entry.package_hash == digest and entry.usable and entry.status == "released"
    assert registry.latest("aurora-glass").key.version == "1.1.0"


def test_old_paths_unchanged(client):
    lead = full_cafe(client)
    v1 = client.post(f"{API}/demos", json={"business_id": lead["id"]})
    assert v1.status_code == 201 and spec_of(client, v1.json()[0]["id"])["schema_version"] == 1
    stage3 = client.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "noir-cinema"})
    assert stage3.status_code == 201
    assert "autofill" not in spec_of(client, stage3.json()["id"])     # pre-stage-7 JSON shape kept
