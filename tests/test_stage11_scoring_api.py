"""Stage 11.1: stored lead scores — kept fresh after every change, the rules API, the
list's score sort and filters. A score never changes the CRM data it is made from."""
from sqlalchemy import delete, func, select, update

from app.models import Business, LeadScore
from app.models.crm import CrmStatus
from app.models.scoring import ScoreTier
from app.services.crm import leads as lead_service
from app.services.scoring import service
from app.services.scoring.refresher import ScoreRefresher
from app.services.scoring.rules import load_rules
from tests.crm_data import create_lead, set_status


def add_contact(client, lead_id, kind, value):
    response = client.post(f"/api/crm/leads/{lead_id}/contacts", json={"type": kind, "value": value})
    assert response.status_code == 201, response.text


def add_interaction(client, lead_id, kind, text="Розмова"):
    response = client.post(f"/api/crm/leads/{lead_id}/interactions", json={"kind": kind, "text": text})
    assert response.status_code == 201, response.text


def no_website(client, lead_id):
    response = client.post(f"/api/verification/businesses/{lead_id}/manual",
                           json={"decision": "NO_WEBSITE"})
    assert response.status_code == 200, response.text


def row(client, lead_id) -> dict:
    """The lead's row in the list: shows the STORED score."""
    items = client.get("/api/crm/leads", params={"limit": 200}).json()["items"]
    return next(item for item in items if item["id"] == lead_id)


def detail(client, lead_id) -> dict:
    response = client.get(f"/api/scoring/leads/{lead_id}")
    assert response.status_code == 200, response.text
    return response.json()


def factor(score, key):
    return next(f for f in score["factors"] if f["key"] == key)


def test_a_new_lead_is_scored_right_after_it_is_saved(client):
    lead = create_lead(client, "Кава", phone="067 123 45 67")
    assert (row(client, lead["id"])["score"], row(client, lead["id"])["score_tier"]) == (20, "COLD")
    score = detail(client, lead["id"])
    assert score["fresh"] is True and score["tier_label"] == "Холодний"
    assert score["rules_version"] == "1:0" and score["completeness"] == 20
    assert factor(score, "reachability")["detail"] == "Є телефон"
    assert factor(score, "website")["known"] is False
    card = client.get(f"/api/crm/leads/{lead['id']}").json()
    assert card["score"] == 20 and card["score_detail"]["score"] == 20 and card["tags"] == []


def test_every_change_of_the_lead_refreshes_its_score(client):
    lead = create_lead(client, "Барбершоп", phone="067 123 45 67")
    lead_id = lead["id"]
    no_website(client, lead_id)                       # +35
    assert row(client, lead_id)["score"] == 55
    add_contact(client, lead_id, "INSTAGRAM", "https://instagram.com/barber")  # +10 online
    assert row(client, lead_id)["score"] == 65
    add_interaction(client, lead_id, "CLIENT_REPLY", "Цікаво, надішліть приклад")  # +10
    assert (row(client, lead_id)["score"], row(client, lead_id)["score_tier"]) == (75, "HOT")
    set_status(client, lead_id, CrmStatus.REJECTED)  # -30
    assert row(client, lead_id)["score"] == 45
    set_status(client, lead_id, CrmStatus.CLIENT)
    assert (row(client, lead_id)["score"], row(client, lead_id)["score_tier"]) == (0, "EXCLUDED")
    assert "клієнт" in detail(client, lead_id)["excluded_reason"]


def test_scoring_never_changes_priority_statuses_or_history(client):
    lead = create_lead(client, "Квіти", phone="067 123 45 67", priority="LOW")
    no_website(client, lead["id"])
    before = client.get(f"/api/crm/leads/{lead['id']}").json()
    history = client.get(f"/api/crm/leads/{lead['id']}/history").json()
    rules = client.get("/api/scoring/rules").json()["rules"]
    rules["weights"]["website"] = 80
    assert client.put("/api/scoring/rules", json=rules).status_code == 200
    assert client.post("/api/scoring/recalculate").status_code == 200
    after = client.get(f"/api/crm/leads/{lead['id']}").json()
    assert after["score"] != before["score"]
    for key in ("priority", "crm_status", "website_status", "status_is_manual", "updated_at"):
        assert after[key] == before[key], key
    assert after["priority"] == "LOW" and after["website_status"] == "MANUAL_CONFIRMED_NO_WEBSITE"
    assert client.get(f"/api/crm/leads/{lead['id']}/history").json() == history


def test_rules_api_validates_saves_and_resets(client):
    categories = client.get("/api/categories").json()
    category_id = categories[0]["id"]
    lead = create_lead(client, "Сервіс", phone="067 123 45 67", category_id=category_id)
    data = client.get("/api/scoring/rules").json()
    assert data["rules"]["revision"] == 0 and data["rules"]["version"] == "1:0"
    assert [f["key"] for f in data["factors"]] == ["website", "reachability", "online", "active",
                                                  "niche", "response"]
    assert [p["key"] for p in data["penalties"]] == ["closed", "rejected"]
    category = next(c for c in data["categories"] if c["id"] == category_id)
    assert category["leads"] == 1 and category["value"] is None
    assert data["status"]["ready"] is True

    rules = data["rules"]
    bad = {**rules, "thresholds": {"hot": 40, "warm": 50}}
    assert client.put("/api/scoring/rules", json=bad).status_code == 422
    zero = {**rules, "weights": {k: 0 for k in rules["weights"]}}
    assert client.put("/api/scoring/rules", json=zero).status_code == 422
    assert client.put("/api/scoring/rules", json={**rules, "niche_values": {"x": "HIGH"}}) \
        .status_code == 422

    rules["niche_values"] = {str(category_id): "HIGH", "999999": "LOW"}
    saved = client.put("/api/scoring/rules", json=rules).json()
    assert saved["rules"]["niche_values"] == {str(category_id): "HIGH"}  # unknown id dropped
    assert saved["rules"]["revision"] == 1 and saved["rules"]["version"] == "1:1"
    assert saved["status"]["stale"] == 0  # recalculated (no background thread in tests)
    score = detail(client, lead["id"])
    assert score["rules_version"] == "1:1" and factor(score, "niche")["fraction"] == 1.0
    assert row(client, lead["id"])["score"] == round(100 * (20 + 15) / 100)

    changed = {**saved["rules"], "weights": {**saved["rules"]["weights"], "website": 5}}
    assert client.put("/api/scoring/rules", json=changed).json()["rules"]["weights"]["website"] == 5
    reset = client.post("/api/scoring/rules/reset").json()["rules"]
    assert reset["weights"]["website"] == 35 and reset["revision"] == 3
    assert reset["niche_values"] == {str(category_id): "HIGH"}  # the user's niches stay


def test_status_and_lead_score_endpoints(client):
    first = create_lead(client, "Один", phone="067 123 45 61")
    create_lead(client, "Два")
    status = client.get("/api/scoring/status").json()
    assert status["ready"] is True and status["total"] == 2 and status["stale"] == 0
    assert status["scored"] == 2 and set(status["tiers"]) == set(ScoreTier.ALL)
    assert status["tiers"]["COLD"] == 2 and status["background"] is False
    assert client.get("/api/scoring/leads/999999").status_code == 404
    assert detail(client, first["id"])["business_id"] == first["id"]


def test_list_sorts_and_filters_by_score(client):
    zero = create_lead(client, "Нуль")                                       # 0
    phone = create_lead(client, "Телефон", phone="067 123 45 61")            # 20
    best = create_lead(client, "Найкращий", phone="067 123 45 62")
    no_website(client, best["id"])                                           # 55
    client_lead = create_lead(client, "Клієнт", phone="067 123 45 63", crm_status="CLIENT")

    def names(**params):
        body = client.get("/api/crm/leads", params=params).json()
        return [item["name"] for item in body["items"]]

    # ties (0 and the excluded client's 0) by name
    assert names(sort="score", direction="desc") == ["Найкращий", "Телефон", "Клієнт", "Нуль"]
    assert names(sort="score", direction="asc") == ["Клієнт", "Нуль", "Телефон", "Найкращий"]
    assert names(score_tier="WARM") == ["Найкращий"]
    assert sorted(names(score_tier=["COLD", "EXCLUDED"])) == ["Клієнт", "Нуль", "Телефон"]
    assert names(score_tier="EXCLUDED") == ["Клієнт"]
    assert sorted(names(score_min=20)) == ["Найкращий", "Телефон"]  # EXCLUDED never counts
    assert names(score_min=56) == []
    assert client.get("/api/crm/leads", params={"score_tier": "SUPER"}).status_code == 422
    assert client.get("/api/crm/leads", params={"score_min": 101}).status_code == 422
    ids = client.get("/api/crm/leads/ids", params={"score_tier": "WARM"}).json()
    assert ids["ids"] == [best["id"]]
    assert row(client, zero["id"])["score"] == 0 and row(client, phone["id"])["score"] == 20
    assert row(client, client_lead["id"])["score_tier"] == "EXCLUDED"


def test_sort_by_score_puts_unscored_leads_last(db):
    from tests.verification_jobs_data import add_business

    scored = add_business(db, "Є бал")
    pending = add_business(db, "Ще без балу", phone=None)
    db.execute(delete(LeadScore).where(LeadScore.business_id == pending.id))
    db.commit()
    for direction in ("desc", "asc"):
        page = lead_service.list_leads(db, lead_service.LeadFilters(), sort="score",
                                       direction=direction, limit=10, offset=0)
        assert [item.id for item in page.items][-1] == pending.id
        assert page.items[-1].score is None
    none = lead_service.list_leads(db, lead_service.LeadFilters(score_tier=[ScoreTier.NONE]),
                                   sort="name", direction="asc", limit=10, offset=0)
    assert [item.id for item in none.items] == [pending.id]
    # the card explains a lead without a row anyway (calculated on the fly, not stored)
    explained = service.score_detail(db, pending.id)
    assert explained.fresh is False and explained.score == 0
    assert db.get(LeadScore, pending.id) is None and scored.id


def test_refresh_stale_recalculates_missing_old_and_outdated_rows(db):
    from tests.verification_jobs_data import add_business

    items = [add_business(db, f"Кава {i}", phone=f"+38067000000{i}") for i in range(6)]
    assert service.stale_ids(db, load_rules(db).version) == []
    db.execute(delete(LeadScore).where(LeadScore.business_id == items[0].id))
    db.execute(update(LeadScore).where(LeadScore.business_id == items[1].id)
               .values(rules_version="0:0"))
    # a change made without the ORM (another tool, or while the app was stopped)
    db.execute(update(Business).where(Business.id == items[2].id)
               .values(updated_at=func.datetime("now", "+1 hour")))
    db.execute(update(Business).where(Business.id == items[3].id).values(is_deleted=True))
    db.commit()
    assert set(service.stale_ids(db, load_rules(db).version)) == {items[0].id, items[1].id,
                                                                    items[2].id}
    assert service.refresh_stale(db) == 3
    assert service.stale_ids(db, load_rules(db).version) == []
    assert db.get(LeadScore, items[3].id) is None  # the deleted lead's row is gone
    assert db.scalar(select(func.count()).select_from(LeadScore)) == 5


def test_the_background_refresher_runs_in_batches(db, monkeypatch):
    from app.database.session import get_session_factory
    from tests.verification_jobs_data import add_business

    for i in range(7):
        add_business(db, f"Піца {i}", phone=None)
    db.execute(delete(LeadScore))
    db.commit()
    monkeypatch.setattr(service, "BATCH", 3)
    refresher = ScoreRefresher(get_session_factory(), pause=0)
    assert refresher.run_once() == 7
    assert refresher.running is False and refresher.last_run_at is not None
    assert db.scalar(select(func.count()).select_from(LeadScore)) == 7
    assert refresher.run_once() == 0


def test_a_merge_moves_the_score_to_the_lead_that_stays(db):
    from app.services.deduplication.service import merge_businesses
    from tests.verification_jobs_data import add_business

    keep = add_business(db, "Кава", phone=None)
    drop = add_business(db, "Кава", phone="+380501112233")
    assert db.get(LeadScore, keep.id).score == 0
    merge_businesses(db, keep=keep, drop=drop)
    db.commit()
    db.expire_all()
    assert db.get(LeadScore, drop.id) is None
    assert db.get(LeadScore, keep.id).score == 20  # the moved phone counts now


def test_a_failing_recalculation_never_breaks_the_users_change(client, monkeypatch):
    lead = create_lead(client, "Ресторан")

    def boom(*args, **kwargs):
        raise RuntimeError("scoring is broken")

    monkeypatch.setattr(service, "store", boom)
    response = client.patch(f"/api/crm/leads/{lead['id']}", json={"priority": "HIGH"})
    assert response.status_code == 200 and response.json()["priority"] == "HIGH"
    monkeypatch.undo()
    assert client.get(f"/api/crm/leads/{lead['id']}").json()["priority"] == "HIGH"
    assert detail(client, lead["id"])["fresh"] is False  # explained on the fly until refreshed
    assert client.get("/api/scoring/leads/abc").status_code == 422
