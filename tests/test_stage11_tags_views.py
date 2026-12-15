"""Stage 11.1: tags (labels only), saved views of the lead list and the Ctrl+K search."""
from sqlalchemy import select

from app.models import ActivityLog, BusinessTag
from app.models.crm import ActivityEntity
from app.services.crm import tags as tag_service
from app.services.crm import views as view_service
from tests.crm_data import create_lead, error_code


def new_tag(client, name, color="blue"):
    response = client.post("/api/crm/tags", json={"name": name, "color": color})
    assert response.status_code == 201, response.text
    return response.json()


def lead_tags(client, lead_id):
    return [t["name"] for t in client.get(f"/api/crm/leads/{lead_id}").json()["tags"]]


def history_texts(client, lead_id):
    return [entry["summary"] for entry in client.get(f"/api/crm/leads/{lead_id}/history").json()]


# ---------- tags ----------

def test_tag_list_create_rename_and_validation(client):
    hot = new_tag(client, "  Перевірити   в березні ", "orange")
    assert hot["name"] == "Перевірити в березні" and hot["color"] == "orange"
    duplicate = client.post("/api/crm/tags", json={"name": "перевірити В БЕРЕЗНІ"})
    assert duplicate.status_code == 409 and error_code(duplicate) == "tag_exists"
    for bad in ({"name": "   "}, {"name": "x" * 41}, {"name": "Ок", "color": "black"}):
        assert client.post("/api/crm/tags", json=bad).status_code == 422, bad
    other = new_tag(client, "Мережа")
    renamed = client.patch(f"/api/crm/tags/{other['id']}", json={"name": "Мережа закладів",
                                                                   "color": "teal"})
    assert renamed.status_code == 200
    assert (renamed.json()["name"], renamed.json()["color"]) == ("Мережа закладів", "teal")
    clash = client.patch(f"/api/crm/tags/{other['id']}", json={"name": "ПЕРЕВІРИТИ в березні"})
    assert clash.status_code == 409
    assert client.patch("/api/crm/tags/999", json={"color": "red"}).status_code == 404
    listed = client.get("/api/crm/tags").json()
    assert [t["name"] for t in listed] == ["Мережа закладів", "Перевірити в березні"]
    assert all(t["leads"] == 0 for t in listed)


def test_tag_limit(client, monkeypatch):
    monkeypatch.setattr(tag_service, "MAX_TAGS", 2)
    new_tag(client, "Один")
    new_tag(client, "Два")
    response = client.post("/api/crm/tags", json={"name": "Три"})
    assert response.status_code == 422 and "міток" in response.json()["error"]["message"]


def test_tags_on_a_lead_are_logged_and_change_nothing_else(client):
    lead = create_lead(client, "Кава", phone="067 123 45 67", priority="HIGH")
    before = client.get(f"/api/crm/leads/{lead['id']}").json()
    tag = new_tag(client, "VIP")
    added = client.post(f"/api/crm/leads/{lead['id']}/tags", json={"tag_id": tag["id"]})
    assert added.status_code == 200 and [t["name"] for t in added.json()] == ["VIP"]
    # by name: an existing tag is reused (any case), a new one is created
    assert client.post(f"/api/crm/leads/{lead['id']}/tags", json={"name": "vip"}).status_code == 200
    created = client.post(f"/api/crm/leads/{lead['id']}/tags", json={"name": "Новий", "color": "pink"})
    assert [t["name"] for t in created.json()] == ["VIP", "Новий"]  # by name
    assert len(client.get("/api/crm/tags").json()) == 2
    assert client.post(f"/api/crm/leads/{lead['id']}/tags", json={}).status_code == 422
    assert client.post(f"/api/crm/leads/{lead['id']}/tags", json={"tag_id": 999}).status_code == 404
    assert client.post("/api/crm/leads/999999/tags", json={"tag_id": tag["id"]}).status_code == 404

    after = client.get(f"/api/crm/leads/{lead['id']}").json()
    for key in ("crm_status", "priority", "website_status", "score"):
        assert after[key] == before[key], key
    removed = client.delete(f"/api/crm/leads/{lead['id']}/tags/{tag['id']}")
    assert removed.status_code == 200 and [t["name"] for t in removed.json()] == ["Новий"]
    texts = history_texts(client, lead["id"])
    assert "Додано мітку «VIP»" in texts and "Знято мітку «VIP»" in texts
    assert "Додано мітку «Новий»" in texts


def test_per_lead_limit(client, monkeypatch):
    monkeypatch.setattr(tag_service, "MAX_PER_LEAD", 1)
    lead = create_lead(client, "Кава")
    assert client.post(f"/api/crm/leads/{lead['id']}/tags", json={"name": "Перша"}).status_code == 200
    second = client.post(f"/api/crm/leads/{lead['id']}/tags", json={"name": "Друга"})
    assert second.status_code == 422
    assert [t["name"] for t in client.get("/api/crm/tags").json()] == ["Перша"]  # rolled back


def test_bulk_tags_and_the_tag_filter(client):
    a = create_lead(client, "Аптека")
    b = create_lead(client, "Барбершоп")
    c = create_lead(client, "Ветклініка", crm_status="DO_NOT_CONTACT")
    tag = new_tag(client, "Березень")
    result = client.post("/api/crm/leads/bulk/tags",
                         json={"business_ids": [a["id"], b["id"], c["id"], 999999], "tag_id": tag["id"]})
    assert result.status_code == 200
    body = result.json()
    assert (body["requested"], body["updated"], body["unchanged"], body["not_found"]) == (4, 3, 0, 1)
    again = client.post("/api/crm/leads/bulk/tags", json={"business_ids": [a["id"]], "tag_id": tag["id"]})
    assert again.json()["unchanged"] == 1 and again.json()["updated"] == 0

    def names(**params):
        return sorted(i["name"] for i in client.get("/api/crm/leads", params=params).json()["items"])

    other = new_tag(client, "Інше")
    client.post(f"/api/crm/leads/{a['id']}/tags", json={"tag_id": other["id"]})
    assert names(tag=tag["id"]) == ["Аптека", "Барбершоп", "Ветклініка"]
    assert names(tag=[other["id"]]) == ["Аптека"]
    removed = client.post("/api/crm/leads/bulk/tags",
                          json={"business_ids": [a["id"], b["id"]], "tag_id": tag["id"], "action": "remove"})
    assert removed.json()["updated"] == 2
    assert names(tag=tag["id"]) == ["Ветклініка"]
    assert names(tag="none") == ["Барбершоп"]
    assert names(tag=["none", str(other["id"])]) == ["Аптека", "Барбершоп"]
    assert client.get("/api/crm/leads", params={"tag": "abc"}).status_code == 422
    row = next(i for i in client.get("/api/crm/leads").json()["items"] if i["id"] == a["id"])
    assert [t["name"] for t in row["tags"]] == ["Інше"]
    listed = {t["name"]: t["leads"] for t in client.get("/api/crm/tags").json()}
    assert listed == {"Березень": 1, "Інше": 1}
    assert "Знято мітку «Березень»" in history_texts(client, b["id"])


def test_deleting_a_tag_keeps_the_leads_and_writes_history(client):
    lead = create_lead(client, "Кава")
    tag = new_tag(client, "Тимчасова")
    client.post(f"/api/crm/leads/{lead['id']}/tags", json={"tag_id": tag["id"]})
    assert client.delete(f"/api/crm/tags/{tag['id']}").status_code == 204
    assert client.get(f"/api/crm/leads/{lead['id']}").status_code == 200
    assert lead_tags(client, lead["id"]) == []
    assert "Мітку «Тимчасова» видалено зі списку міток" in history_texts(client, lead["id"])
    assert client.delete(f"/api/crm/tags/{tag['id']}").status_code == 404


def test_a_merge_moves_tags_to_the_lead_that_stays(db):
    from app.schemas.crm import LeadTagAdd
    from app.services.deduplication.service import merge_businesses
    from tests.verification_jobs_data import add_business

    keep = add_business(db, "Кава")
    drop = add_business(db, "Кава", phone="+380501112233")
    tag_service.add_to_lead(db, keep.id, LeadTagAdd(name="Спільна"))
    tag_service.add_to_lead(db, drop.id, LeadTagAdd(name="Спільна"))
    tag_service.add_to_lead(db, drop.id, LeadTagAdd(name="Лише в дубліката"))
    merge_businesses(db, keep=keep, drop=drop)
    db.commit()
    assert [t.name for t in tag_service.lead_tags(db, keep.id)] == ["Лише в дубліката", "Спільна"]
    assert db.scalars(select(BusinessTag).where(BusinessTag.business_id == drop.id)).all() == []
    logged = db.scalars(select(ActivityLog).where(ActivityLog.entity_type == ActivityEntity.TAG))
    assert len(logged.all()) == 3


# ---------- saved views ----------

def test_views_keep_only_known_and_valid_parameters(client):
    tag = new_tag(client, "VIP")
    query = ("?crm_status=NEW&crm_status=NEW&crm_status=BOGUS&priority=HIGH&score_tier=HOT"
             f"&tag={tag['id']}&tag=none&score_min=150&score_min=60&sort=score:desc&sort=name:asc"
             "&offset=50&limit=200&q=<script>&city=Київ&evil=1&website_status=nope&category_id=0")
    view = client.post("/api/crm/views", json={"name": "Гарячі", "query": query})
    assert view.status_code == 201, view.text
    assert view.json()["query"] == (
        "crm_status=NEW&priority=HIGH&score_tier=HOT"
        f"&tag={tag['id']}&tag=none&score_min=60&sort=score%3Adesc&q=%3Cscript%3E"
        "&city=%D0%9A%D0%B8%D1%97%D0%B2")
    assert view.json()["count"] == 0 and view.json()["pinned"] is True
    assert view_service.clean_query("") == ""
    assert view_service.clean_query("sort=evil:asc&crm_status=IN_WORK") == "crm_status=IN_WORK"


def test_views_crud_names_counts_and_order(client):
    create_lead(client, "Кава")
    create_lead(client, "Чай", crm_status="TO_CONTACT")
    first = client.post("/api/crm/views", json={"name": "Нові", "query": "crm_status=NEW"}).json()
    second = client.post("/api/crm/views", json={"name": "Усі", "query": "", "pinned": False}).json()
    third = client.post("/api/crm/views", json={"name": "До контакту",
                                                "query": "crm_status=TO_CONTACT"}).json()
    assert [first["position"], second["position"], third["position"]] == [1, 2, 3]
    dup = client.post("/api/crm/views", json={"name": "нові", "query": ""})
    assert dup.status_code == 409 and error_code(dup) == "view_exists"
    assert client.post("/api/crm/views", json={"name": "  "}).status_code == 422
    assert client.post("/api/crm/views", json={"name": "x" * 61}).status_code == 422

    counted = client.get("/api/crm/views", params={"counts": "true"}).json()
    assert [(v["name"], v["count"]) for v in counted] == [("Нові", 1), ("Усі", 2), ("До контакту", 1)]
    assert all(v["count"] is None for v in client.get("/api/crm/views").json())

    order = client.put("/api/crm/views/order", json={"ids": [third["id"], first["id"]]}).json()
    assert [v["name"] for v in order] == ["До контакту", "Нові", "Усі"]
    patched = client.patch(f"/api/crm/views/{first['id']}",
                           json={"name": "Нові ліди", "pinned": False, "query": "priority=LOW"})
    assert patched.status_code == 200
    assert (patched.json()["name"], patched.json()["pinned"], patched.json()["query"]) == \
        ("Нові ліди", False, "priority=LOW")
    assert client.patch(f"/api/crm/views/{first['id']}", json={"name": "Усі"}).status_code == 409
    assert client.delete(f"/api/crm/views/{second['id']}").status_code == 204
    assert client.delete(f"/api/crm/views/{second['id']}").status_code == 404
    assert [v["name"] for v in client.get("/api/crm/views").json()] == ["До контакту", "Нові ліди"]


def test_view_limit(client, monkeypatch):
    monkeypatch.setattr(view_service, "MAX_VIEWS", 1)
    assert client.post("/api/crm/views", json={"name": "Один"}).status_code == 201
    assert client.post("/api/crm/views", json={"name": "Два"}).status_code == 422


# ---------- Ctrl+K ----------

def test_quick_search_finds_leads_views_and_tags(client):
    create_lead(client, "Кав'ярня «Рута»", phone="067 123 45 67", city_name="Львів")
    create_lead(client, "Рутина Студія")
    create_lead(client, "Піцерія")
    client.post("/api/crm/views", json={"name": "Рута і компанія", "query": "q=Рута"})
    new_tag(client, "Рутинні")
    found = client.get("/api/crm/quick-search", params={"q": "рут"}).json()
    assert found["ready"] is True
    assert sorted(lead["name"] for lead in found["leads"]) == ["Кав'ярня «Рута»", "Рутина Студія"]
    ruta = next(lead for lead in found["leads"] if lead["name"] == "Кав'ярня «Рута»")
    assert ruta["city_name"] == "Львів" and ruta["score"] == 20 and ruta["score_tier"] == "COLD"
    assert [v["name"] for v in found["views"]] == ["Рута і компанія"]
    assert [t["name"] for t in found["tags"]] == ["Рутинні"]
    by_phone = client.get("/api/crm/quick-search", params={"q": "0671234567"}).json()
    assert [lead["name"] for lead in by_phone["leads"]] == ["Кав'ярня «Рута»"]
    empty = client.get("/api/crm/quick-search", params={"q": "  "}).json()
    assert empty == {"leads": [], "views": [], "tags": [], "ready": True}
