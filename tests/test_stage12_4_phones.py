"""Stage 12.4 (2.2.0): «Цей телефон також є в інших лідах» — the leads that share a phone.

Listing never merges or changes anything; «Об'єднати» goes through the duplicates
mechanism only on request and keeps the lead the person chose; «Це різні бізнеси» rejects
the pair. No network anywhere."""
from sqlalchemy import func, select

from app.database.session import get_session_factory
from app.models import Business, Contact, DuplicateCandidate
from tests.crm_data import create_lead, error_code, set_status
from tests.demo_data import create_business


def matches(client, lead_id) -> dict:
    response = client.get(f"/api/crm/leads/{lead_id}/phone-matches")
    assert response.status_code == 200, response.text
    return response.json()


def candidates() -> int:
    with get_session_factory()() as db:
        return db.scalar(select(func.count(DuplicateCandidate.id)))


def three(client):
    a = create_business(client, "Кава на Ринку", phone="+380671234567", city_name="Львів")
    b = create_business(client, "Кава на Ринку 2", phone="067 123 45 67", city_name="Київ")
    c = create_business(client, "Шиномонтаж", phone="+380501112233")
    return a, b, c


def test_other_leads_with_the_phone_are_listed(client):
    a, b, c = three(client)
    set_status(client, b["id"], "TO_CONTACT")
    body = matches(client, a["id"])
    assert body["phones"] == ["+380671234567"] and body["total"] == 1
    assert body["truncated"] is False
    match = body["matches"][0]
    assert match["lead"]["id"] == b["id"] and match["lead"]["city_name"] == "Київ"
    assert match["lead"]["crm_status"] == "TO_CONTACT"
    assert match["lead"]["crm_status_label"] == "До контакту"
    assert match["phones"] == ["+380671234567"] and match["candidate_id"] is None
    assert matches(client, c["id"])["matches"] == []
    assert matches(client, b["id"])["matches"][0]["lead"]["id"] == a["id"]


def test_listing_merges_nothing(client):
    a, b, _ = three(client)
    before = candidates()
    for _ in range(3):
        matches(client, a["id"])
    assert candidates() == before
    for lead in (a, b):
        assert client.get(f"/api/crm/leads/{lead['id']}").status_code == 200


def test_deleted_leads_and_contacts_are_not_matches(client):
    a, b, _ = three(client)
    with get_session_factory()() as db:
        db.get(Business, b["id"]).is_deleted = True
        db.commit()
    assert matches(client, a["id"])["matches"] == []
    lead = create_lead(client, "Без телефону")
    assert matches(client, lead["id"]) == {"business_id": lead["id"], "phones": [],
                                           "matches": [], "total": 0, "truncated": False}


def test_merge_keeps_the_chosen_lead(client):
    a, b, _ = three(client)
    email = client.post(f"/api/crm/leads/{a['id']}/contacts",
                        json={"type": "EMAIL", "value": "kava@rynok-kava.com.ua"})
    assert email.status_code == 201, email.text
    merged = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{b['id']}/merge",
                         json={"keep_id": b["id"]})
    assert merged.status_code == 200, merged.text
    body = merged.json()
    assert body["kept_business_id"] == b["id"] and body["merged_business_id"] == a["id"]
    assert client.get(f"/api/crm/leads/{a['id']}").status_code == 404
    with get_session_factory()() as db:
        values = set(db.scalars(select(Contact.value_normalized).where(
            Contact.business_id == b["id"], Contact.deleted_at.is_(None))))
        pair = db.get(DuplicateCandidate, body["candidate_id"])
        assert pair.status == "MERGED"
    assert "kava@rynok-kava.com.ua" in values and "+380671234567" in values


def test_merge_needs_a_valid_choice_and_a_shared_phone(client):
    a, b, c = three(client)
    wrong = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{b['id']}/merge",
                        json={"keep_id": c["id"]})
    assert wrong.status_code == 422
    missing = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{b['id']}/merge", json={})
    assert missing.status_code == 422
    unrelated = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{c['id']}/merge",
                            json={"keep_id": a["id"]})
    assert unrelated.status_code == 409 and error_code(unrelated) == "no_shared_phone"
    same = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{a['id']}/merge",
                       json={"keep_id": a["id"]})
    assert same.status_code == 422
    assert candidates() == 0
    for lead in (a, b, c):
        assert client.get(f"/api/crm/leads/{lead['id']}").status_code == 200


def test_different_businesses_stay_and_the_mark_is_shown(client):
    a, b, _ = three(client)
    different = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{b['id']}/different")
    assert different.status_code == 200, different.text
    assert different.json()["candidate_status"] == "REJECTED"
    match = matches(client, a["id"])["matches"][0]
    assert match["candidate_status"] == "REJECTED"
    assert match["candidate_id"] == different.json()["candidate_id"]
    again = client.post(f"/api/crm/leads/{b['id']}/phone-matches/{a['id']}/different")
    assert again.status_code == 200 and again.json()["candidate_id"] == match["candidate_id"]
    assert candidates() == 1
    # a later explicit merge request still wins
    merged = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{b['id']}/merge",
                         json={"keep_id": a["id"]})
    assert merged.status_code == 200, merged.text
    assert merged.json()["candidate_id"] == match["candidate_id"]


def test_existing_duplicate_pair_is_reused(client):
    a, b, _ = three(client)
    with get_session_factory()() as db:
        low, high = sorted((a["id"], b["id"]))
        db.add(DuplicateCandidate(business_a_id=low, business_b_id=high, score=0.9,
                                  reasons=[{"code": "phone", "text": "Спільний телефон"}],
                                  status="PENDING"))
        db.commit()
    match = matches(client, a["id"])["matches"][0]
    assert match["candidate_status"] == "PENDING" and match["candidate_id"]
    merged = client.post(f"/api/crm/leads/{a['id']}/phone-matches/{b['id']}/merge",
                         json={"keep_id": a["id"]})
    assert merged.status_code == 200 and merged.json()["candidate_id"] == match["candidate_id"]
    assert candidates() == 1
