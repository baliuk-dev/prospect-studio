"""Manual contacts in the CRM card: one contacts table with the collection pipeline,
the same normalisers, per-type primary contact, verified mark and soft delete."""
import pytest
from sqlalchemy import select

from app.database.session import get_session_factory
from app.models import Contact
from app.models.business import ContactType
from app.models.mixins import utcnow
from app.services.contacts.base import ContactMethod, FoundContact
from app.services.contacts.store import add_contacts
from tests.crm_data import create_lead, error_code
from tests.verification_jobs_data import add_business


@pytest.fixture()
def session(client):
    with get_session_factory()() as db:
        yield db


def add(client, lead_id, kind, value, **extra):
    return client.post(f"/api/crm/leads/{lead_id}/contacts",
                       json={"type": kind, "value": value, **extra})


def contacts(client, lead_id) -> list[dict]:
    return client.get(f"/api/crm/leads/{lead_id}/contacts").json()


@pytest.mark.parametrize("kind, value, stored", [
    ("PHONE", "067 123 45 67", "+380671234567"),
    ("PHONE", "+38 (044) 123-45-67", "+380441234567"),
    ("EMAIL", " Info@Kava.UA ", "info@kava.ua"),
    ("INSTAGRAM", "@kava.lviv", "https://www.instagram.com/kava.lviv"),
    ("TELEGRAM", "https://t.me/kava_vn", "https://t.me/kava_vn"),
])
def test_add_contact_uses_the_collection_normalisers(client, kind, value, stored):
    lead = create_lead(client)
    response = add(client, lead["id"], kind, value)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["value"] == stored
    assert body["source"] == "manual"
    assert body["editable"] is True
    assert body["is_primary"] is True  # the first contact of its type


@pytest.mark.parametrize("kind, value", [
    ("PHONE", "12345"),
    ("EMAIL", "kava@"),
    ("INSTAGRAM", "https://example.com/kava"),
    ("OTHER", "просто текст"),
    ("FAX", "+380671234567"),
])
def test_invalid_contacts_are_rejected(client, kind, value):
    lead = create_lead(client)
    assert add(client, lead["id"], kind, value).status_code == 422


def test_existing_value_is_not_added_twice(client):
    lead = create_lead(client, phone="+380671234567")
    response = add(client, lead["id"], "PHONE", "067-123-45-67")
    assert response.status_code == 409
    assert response.json()["error"]["details"]["contact_id"] == lead["contacts"][0]["id"]


def test_primary_is_per_type_and_main_contact_follows_it(client):
    lead = create_lead(client, phone="+380671234567")
    second = add(client, lead["id"], "PHONE", "+380501112233", is_primary=True).json()
    email = add(client, lead["id"], "EMAIL", "info@kava.ua").json()

    rows = {c["value"]: c for c in contacts(client, lead["id"])}
    assert rows["+380501112233"]["is_primary"] is True
    assert rows["+380671234567"]["is_primary"] is False
    assert rows["info@kava.ua"]["is_primary"] is True  # another type keeps its own primary

    first_id = rows["+380671234567"]["id"]
    response = client.patch(f"/api/crm/contacts/{first_id}", json={"is_primary": True})
    assert response.status_code == 200
    detail = client.get(f"/api/crm/leads/{lead['id']}").json()
    assert detail["main_contact"]["id"] == first_id
    assert detail["contacts_count"] == 3
    assert {c["id"] for c in detail["contacts"] if c["is_primary"]} == {first_id, email["id"]}
    assert second["id"] not in {c["id"] for c in detail["contacts"] if c["is_primary"]}
    # "Not primary" is not a request: another contact has to be chosen instead.
    response = client.patch(f"/api/crm/contacts/{first_id}", json={"is_primary": False})
    assert response.status_code == 422


def test_only_manual_contacts_change_their_value(client, session):
    business = add_business(session, phone="+380671234567")  # collected from OSM
    auto = contacts(client, business.id)[0]
    assert auto["editable"] is False

    refused = client.patch(f"/api/crm/contacts/{auto['id']}", json={"value": "+380501112233"})
    assert refused.status_code == 409
    assert error_code(refused) == "contact_not_editable"

    verified = client.patch(f"/api/crm/contacts/{auto['id']}", json={"verified": True}).json()
    assert verified["verified"] is True and verified["verified_at"] is not None
    assert verified["value"] == "+380671234567"
    unverified = client.patch(f"/api/crm/contacts/{auto['id']}", json={"verified": False}).json()
    assert unverified["verified"] is False and unverified["verified_at"] is None

    manual = add(client, business.id, "EMAIL", "old@kava.ua").json()
    edited = client.patch(f"/api/crm/contacts/{manual['id']}", json={"value": "New@Kava.ua"})
    assert edited.status_code == 200
    assert edited.json()["value"] == "new@kava.ua"
    response = client.patch(f"/api/crm/contacts/{manual['id']}", json={"value": "bad"})
    assert response.status_code == 422
    clash = add(client, business.id, "EMAIL", "other@kava.ua").json()
    assert client.patch(f"/api/crm/contacts/{clash['id']}",
                        json={"value": "new@kava.ua"}).status_code == 409


def test_delete_is_soft_and_collection_does_not_bring_it_back(client, session):
    lead = create_lead(client, phone="+380671234567")
    backup = add(client, lead["id"], "PHONE", "+380501112233").json()
    primary_id = lead["contacts"][0]["id"]

    assert client.delete(f"/api/crm/contacts/{primary_id}").status_code == 204
    assert client.delete(f"/api/crm/contacts/{primary_id}").status_code == 404

    left = contacts(client, lead["id"])
    assert [c["id"] for c in left] == [backup["id"]]
    assert left[0]["is_primary"] is True  # another phone took over
    row = session.get(Contact, primary_id)
    assert row.deleted_at is not None and row.is_primary is False

    # A later collection run finds the same number again: it stays deleted.
    stats = add_contacts(session, lead["id"], [FoundContact(
        type=ContactType.PHONE, raw="+380671234567", normalized="+380671234567",
        source="website", obtained_at=utcnow(), method=ContactMethod.TAG)])
    session.commit()
    assert stats.added == 0
    assert len(contacts(client, lead["id"])) == 1
    # Search and filters ignore the deleted value too.
    assert client.get("/api/crm/leads", params={"q": "067 123 45 67"}).json()["total"] == 0

    # Added again by hand -> the same row comes back.
    restored = add(client, lead["id"], "PHONE", "0671234567")
    assert restored.status_code == 201
    assert restored.json()["id"] == primary_id
    session.expire_all()
    assert session.get(Contact, primary_id).deleted_at is None
    actions = [a["action"] for a in client.get(f"/api/crm/leads/{lead['id']}").json()["activity"]
               if a["entity_type"] == "contact"]
    assert {"added", "deleted", "restored"} <= set(actions)


def test_contacts_of_merged_businesses_are_not_editable(client, session):
    keep = add_business(session, "Кава на розі")
    drop = add_business(session, "Кава на розі", phone="+380501112233")
    drop_contact = session.scalar(select(Contact).where(Contact.business_id == drop.id))
    drop_row = session.get(type(drop), drop.id)
    drop_row.is_deleted, drop_row.merged_into_id = True, keep.id
    session.commit()

    assert client.get(f"/api/crm/leads/{drop.id}/contacts").status_code == 404
    assert client.patch(f"/api/crm/contacts/{drop_contact.id}",
                        json={"verified": True}).status_code == 404
