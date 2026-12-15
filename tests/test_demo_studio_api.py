"""Demo Studio (stage 9) API: creating, editing, saving, previewing and deleting demos.

Every request goes through the real app with a temporary database; no network is used.
"""
import json
import re

from fastapi.testclient import TestClient

from tests.demo_data import (
    ALL_DESIGNS,
    create_business,
    create_demo,
    detail,
    error_code,
    png,
    save,
    section,
    upload,
)


def lead_state(client, lead_id: int) -> dict:
    lead = client.get(f"/api/crm/leads/{lead_id}").json()
    return {key: lead[key] for key in ("name", "crm_status", "priority", "website_status",
                                       "address", "city_name", "updated_at")} | {
        "contacts": sorted((c["type"], c["value"]) for c in lead["contacts"])}


def test_catalog_describes_designs_templates_and_sections(client):
    catalog = client.get("/api/demo-studio/catalog").json()
    assert [d["key"] for d in catalog["designs"]] == list(ALL_DESIGNS)
    assert len(catalog["templates"]) == 10
    assert len(catalog["sections"]) == 14
    assert {"hero", "contact", "booking", "testimonials"} <= {s["key"] for s in catalog["sections"]}
    assert catalog["limits"]["upload_mb"] == 5 and catalog["limits"]["sections"] == 30
    assert all(icon["svg"].startswith("<svg") for icon in catalog["icons"])
    designs = client.get("/api/demo-studio/designs").json()
    assert all(d["palettes"] and d["traits"] for d in designs)


def test_template_is_suggested_for_a_business(client):
    barber = create_business(client, "Барбершоп Чуб")
    plain = create_business(client, "ТОВ Ромашка")
    assert client.get(f"/api/demo-studio/templates?business_id={barber['id']}").json()[
        "suggested"] == "barbershop"
    assert client.get(f"/api/demo-studio/templates?business_id={plain['id']}").json()[
        "suggested"] is None
    assert client.get("/api/demo-studio/templates?business_id=999").status_code == 404


def test_generate_returns_a_spec_without_saving(client):
    lead = create_business(client, "Кав'ярня «Ранок»", city_name="Львів")
    response = client.post("/api/demo-studio/generate",
                           json={"business_id": lead["id"], "template": "coffee_shop",
                                 "design": "editorial_minimal"})
    assert response.status_code == 200, response.text
    spec = response.json()["spec"]
    assert spec["category"] == "coffee_shop" and spec["design_system"] == "editorial_minimal"
    assert spec["business"]["phones"] == ["+380671234567"]
    assert client.get("/api/demo-studio/demos").json()["total"] == 0


def test_create_demo_and_open_it(client):
    lead = create_business(client, "Кав'ярня «Ранок»", email="hello@ranok.ua",
                           instagram="https://instagram.com/ranok", city_name="Львів",
                           address="вул. Липова, 3")
    demo = create_demo(client, lead["id"], template="cafe", design="premium_dark")
    assert demo["title"] == "Кав'ярня «Ранок» · Premium Dark"
    assert demo["status"] == "DRAFT" and demo["revision"] == 1
    data = detail(client, demo["id"])
    assert data["versions"] == 1 and data["business_live"] is True
    spec = data["site_spec"]
    assert spec["business"]["id"] == lead["id"]
    assert spec["business"]["emails"] == ["hello@ranok.ua"]
    assert spec["business"]["socials"][0]["platform"] == "instagram"
    assert data["sections_total"] == len(spec["sections"]) == data["sections_visible"]
    assert client.get("/api/demo-studio/demos/999").status_code == 404


def test_create_four_variants_at_once(client):
    lead = create_business(client)
    response = client.post("/api/demo-studio/demos",
                           json={"business_id": lead["id"], "designs": list(ALL_DESIGNS),
                                 "title": "Ранок"})
    assert response.status_code == 201, response.text
    demos = response.json()
    assert [d["design_system"] for d in demos] == list(ALL_DESIGNS)
    assert len({d["category_template"] for d in demos}) == 1
    assert demos[0]["title"] == "Ранок · Apple Glass"


def test_create_validates_its_input(client):
    lead = create_business(client)
    bad = [({"business_id": lead["id"], "design": "flash"}, 422),
           ({"business_id": lead["id"], "template": "bank"}, 422),
           ({"business_id": lead["id"], "design": "premium_dark", "palette": "silver"}, 422),
           ({"business_id": 999}, 404),
           ({"business_id": lead["id"], "unknown": 1}, 422)]
    for body, status in bad:
        assert client.post("/api/demo-studio/demos", json=body).status_code == status, body
    assert client.get("/api/demo-studio/demos").json()["total"] == 0


def test_demo_work_never_changes_the_business_card(client):
    lead = create_business(client, email="a@b.ua", city_name="Київ", address="вул. Хрещатик, 1")
    before = lead_state(client, lead["id"])
    demo = create_demo(client, lead["id"])
    spec = detail(client, demo["id"])["site_spec"]
    spec["business"].update(name="Інша назва", phones=["+380501112233"], address="Інша адреса")
    assert save(client, demo["id"], spec, 1).status_code == 200
    client.post(f"/api/demo-studio/demos/{demo['id']}/duplicate", json={})
    client.delete(f"/api/demo-studio/demos/{demo['id']}?confirm=true")
    assert lead_state(client, lead["id"]) == before


def test_save_spec_and_detect_a_stale_revision(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["title"] = "Найкраща кава району"
    first = save(client, demo["id"], spec, 1)
    assert first.status_code == 200, first.text
    assert first.json()["demo"]["revision"] == 2
    assert section(first.json()["spec"], "hero")["content"]["title"] == "Найкраща кава району"

    section(spec, "hero")["content"]["title"] = "Старе вікно"
    stale = save(client, demo["id"], spec, 1)
    assert stale.status_code == 409 and error_code(stale) == "stale_revision"
    assert stale.json()["error"]["details"]["revision"] == 2
    assert section(detail(client, demo["id"])["site_spec"], "hero")["content"]["title"] == \
        "Найкраща кава району"


def test_saved_spec_is_read_back_from_the_database(client, migrated_env):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="hotel", design="modern_motion")
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "about")["visible"] = False
    spec["theme"]["colors"]["accent"] = "#123456"
    assert save(client, demo["id"], spec, 1).status_code == 200

    from app.main import create_app
    with TestClient(create_app()) as fresh:
        stored = detail(fresh, demo["id"])
    assert stored["revision"] == 2 and stored["design_system"] == "modern_motion"
    assert section(stored["site_spec"], "about")["visible"] is False
    assert stored["site_spec"]["theme"]["colors"]["accent"] == "#123456"
    assert stored["sections_visible"] == stored["sections_total"] - 1


def test_invalid_spec_is_rejected_and_nothing_is_stored(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["primary"] = {"kind": "link", "label": "Тиць",
                                                   "target": "javascript:alert(1)"}
    response = save(client, demo["id"], spec, 1)
    assert response.status_code == 422 and error_code(response) == "invalid_spec"
    preview = client.post(f"/api/demo-studio/demos/{demo['id']}/preview", json={"spec": spec})
    assert preview.status_code == 422
    assert detail(client, demo["id"])["revision"] == 1


def test_sections_can_be_added_moved_hidden_and_deleted(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="dentistry")
    spec = detail(client, demo["id"])["site_spec"]
    added = client.post("/api/demo-studio/spec/sections",
                        json={"spec": spec, "type": "testimonials", "after": "about"})
    assert added.status_code == 200, added.text
    spec, new_id = added.json()["spec"], added.json()["section_id"]
    ids = [s["id"] for s in spec["sections"]]
    assert ids[ids.index("about") + 1] == new_id
    assert client.post("/api/demo-studio/spec/sections",
                       json={"spec": spec, "type": "popup"}).status_code == 422

    sections = [s for s in spec["sections"] if s["id"] != "faq"]       # delete
    sections.insert(1, sections.pop(sections.index(section(spec, "booking"))))  # move up
    for number, item in enumerate(sections, start=1):
        item["order"] = number
    spec["sections"] = sections
    section(spec, "team")["visible"] = False                             # hide
    saved = save(client, demo["id"], spec, 1)
    assert saved.status_code == 200, saved.text

    stored = detail(client, demo["id"])["site_spec"]
    order = [s["id"] for s in stored["sections"]]
    assert order[:2] == ["hero", "booking"] and "faq" not in order and new_id in order
    preview = client.post(f"/api/demo-studio/demos/{demo['id']}/preview", json={}).json()
    assert preview["sections"] == [i for i in order if i != "team"]


def test_restyle_endpoint_switches_the_design(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe", design="apple_glass")
    spec = detail(client, demo["id"])["site_spec"]
    response = client.post("/api/demo-studio/spec/design",
                           json={"spec": spec, "design": "editorial_minimal"})
    assert response.status_code == 200, response.text
    styled = response.json()["spec"]
    assert styled["design_system"] == "editorial_minimal"
    assert [s["id"] for s in styled["sections"]] == [s["id"] for s in spec["sections"]]
    assert save(client, demo["id"], styled, 1).json()["demo"]["design_system"] == \
        "editorial_minimal"


def test_list_search_filters_and_sorting(client):
    ranok = create_business(client, "Кав'ярня «Ранок»")
    chub = create_business(client, "Барбершоп Чуб", phone="+380501112233")
    create_demo(client, ranok["id"], design="apple_glass")
    create_demo(client, ranok["id"], design="modern_motion", title="Весняна версія")
    create_demo(client, chub["id"], design="premium_dark")

    def ids(query=""):
        return [d["title"] for d in client.get(f"/api/demo-studio/demos?{query}").json()["items"]]

    assert len(ids()) == 3
    assert ids("q=ранок") == ["Весняна версія", "Кав'ярня «Ранок» · Apple Glass"]
    assert ids(f"business_id={chub['id']}") == ["Барбершоп Чуб · Premium Dark"]
    assert ids("design=modern_motion") == ["Весняна версія"]
    assert ids("template=barbershop") == ["Барбершоп Чуб · Premium Dark"]
    assert ids("sort=title&direction=asc")[0] == "Барбершоп Чуб · Premium Dark"
    page = client.get("/api/demo-studio/demos?limit=2&offset=2").json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert client.get("/api/demo-studio/demos?sort=price").status_code == 422


def test_rename_and_duplicate(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    renamed = client.patch(f"/api/demo-studio/demos/{demo['id']}", json={"title": "Для зустрічі"})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Для зустрічі"
    asset = upload(client, demo["id"], png()).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "gallery")["content"]["images"] = [{"image": asset["id"], "caption": "Зал"}]
    assert save(client, demo["id"], spec, 1).status_code == 200

    copy = client.post(f"/api/demo-studio/demos/{demo['id']}/duplicate", json={})
    assert copy.status_code == 201
    clone = detail(client, copy.json()["id"])
    assert clone["title"] == "Для зустрічі (копія)" and clone["revision"] == 1
    assert len(clone["assets"]) == 1 and clone["assets"][0]["id"] != asset["id"]
    image = section(clone["site_spec"], "gallery")["content"]["images"][0]["image"]
    assert image == clone["assets"][0]["id"]
    assert client.get(clone["assets"][0]["url"]).content == png()


def test_delete_needs_confirmation_and_removes_everything(client, migrated_env):
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    upload(client, demo["id"], png())
    folder = migrated_env / "storage" / "uploads" / str(demo["id"])
    assert len(list(folder.iterdir())) == 1

    refused = client.delete(f"/api/demo-studio/demos/{demo['id']}")
    assert refused.status_code == 422 and error_code(refused) == "confirmation_required"
    assert client.delete(f"/api/demo-studio/demos/{demo['id']}?confirm=true").status_code == 200
    assert not folder.exists()
    assert client.get(f"/api/demo-studio/demos/{demo['id']}").status_code == 404
    lead_after = client.get(f"/api/crm/leads/{lead['id']}").json()
    summaries = [entry["summary"] for entry in lead_after["activity"]]
    assert any(s.startswith("Видалено демо-сайт") for s in summaries)
    assert any(s.startswith("Створено демо-сайт") for s in summaries)


def test_preview_of_unsaved_spec_and_the_saved_page(client):
    lead = create_business(client, phone=None)
    demo = create_demo(client, lead["id"], template="restaurant")
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["title"] = "Чернетка заголовка"
    posted = client.post(f"/api/demo-studio/demos/{demo['id']}/preview",
                         json={"spec": spec, "settle": True})
    assert posted.status_code == 200
    html = posted.json()["html"]
    assert "Чернетка заголовка" in html and 'data-mode="preview"' in html
    assert 'data-settle="1"' in html and "Додайте" in html

    page = client.get(f"/api/demo-studio/demos/{demo['id']}/preview")
    assert page.status_code == 200 and "Чернетка заголовка" not in page.text
    assert 'data-mode="public"' in page.text and "data-ps-field" not in page.text
    csp = page.headers["content-security-policy"]
    assert "sandbox allow-scripts" in csp and "allow-same-origin" not in csp
    assert "frame-ancestors 'self'" in csp
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["x-frame-options"] == "SAMEORIGIN"
    assert page.headers["cache-control"] == "no-store"


def test_preview_image_urls_use_a_trusted_origin(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    asset = upload(client, demo["id"], png()).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["image"] = asset["id"]
    html = client.post(f"/api/demo-studio/demos/{demo['id']}/preview",
                       json={"spec": spec}).json()["html"]
    assert f'src="http://testserver{asset["url"]}"' in html
    evil = client.post(f"/api/demo-studio/demos/{demo['id']}/preview", json={"spec": spec},
                       headers={"host": "evil.test'; script-src *"})
    # 2.0.0: a foreign Host is refused by the request guard before anything is rendered;
    # with ALLOWED_HOSTS="*" the renderer still never trusts it (test_stage11_7_security).
    assert evil.status_code == 400 and "script-src *" not in evil.text


def test_body_size_limit_and_invalid_json(client):
    big = json.dumps({"spec": {"x": "a" * 1_100_000}, "type": "faq"})
    response = client.post("/api/demo-studio/spec/sections", content=big,
                           headers={"content-type": "application/json"})
    assert response.status_code == 413 and error_code(response) == "payload_too_large"
    broken = client.post("/api/demo-studio/spec/sections", content="{not json",
                         headers={"content-type": "application/json"})
    assert broken.status_code == 422 and error_code(broken) == "invalid_json"


def test_lead_card_links_to_its_demos(client):
    lead = create_business(client)
    other = create_business(client, "Інший заклад", phone="+380501112233")
    create_demo(client, lead["id"])
    create_demo(client, other["id"])
    page = client.get(f"/leads/{lead['id']}").text
    for marker in ('id="lc-demos-card"', 'id="lc-demos"', 'id="lc-demo-create"',
                   f'href="/demo-studio?business_id={lead["id"]}"', "Створити демо-сайт"):
        assert marker in page, marker
    script = client.get("/static/js/lead-card.js").text
    assert "/api/demo-studio/demos?business_id=" in script
    listed = client.get(f"/api/demo-studio/demos?business_id={lead['id']}").json()
    assert listed["total"] == 1 and listed["items"][0]["business_id"] == lead["id"]


def test_demo_studio_pages(client):
    page = client.get("/demo-studio").text
    for marker in ('id="ds-root"', 'data-ready="1"', 'id="ds-create-open"',
                   "/static/js/demo-studio.js", "/static/css/demo-studio.css"):
        assert marker in page, marker
    assert 'data-business-id="7"' in client.get("/demo-studio?business_id=7").text
    editor = client.get("/demo-studio/12").text
    for marker in ('id="de-root"', 'data-demo-id="12"', 'id="de-stage"', 'id="de-save"',
                   "/static/js/demo-editor.js"):
        assert marker in editor, marker
    assert re.search(r'href="/demo-studio"[^>]*aria-current="page"', page)
    for name in ("demo-common.js", "demo-studio.js", "demo-editor.js"):
        assert client.get(f"/static/js/{name}").status_code == 200
    assert client.get("/static/css/demo-studio.css").status_code == 200
