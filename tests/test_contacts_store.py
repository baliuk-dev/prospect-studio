"""Contact storage: insert-only, idempotent, one primary per type (SQLite via Alembic)."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.models import Business, Contact
from app.models.business import ContactType as T
from app.services.contacts.base import FoundContact
from app.services.contacts.store import add_contacts, ensure_primary, main_contact
from app.services.deduplication.service import merge_businesses

OLD = datetime(2025, 1, 1, tzinfo=timezone.utc)


def business(db, name="Кава на розі"):
    item = Business(name=name, name_normalized=name.lower(), city_name="Вінниця")
    db.add(item)
    db.flush()
    return item


def found(kind, value, source="website", url="https://kava.ua/", raw=None, at=None):
    return FoundContact(kind, raw or value, value, source, url, at)


def rows(db, business_id):
    return db.scalars(select(Contact).where(Contact.business_id == business_id)
                      .order_by(Contact.id)).all()


def test_add_contacts_and_primary_per_type(db):
    b = business(db)
    stats = add_contacts(db, b.id, [
        found(T.PHONE, "+380671234567", raw="067 123 45 67"),
        found(T.PHONE, "+380441234567"),
        found(T.EMAIL, "info@kava.ua"),
        found(T.PHONE, "+380671234567"),  # repeated in the same batch
    ])
    db.commit()
    assert (stats.added, stats.known) == (3, 1)
    assert stats.added_by_type == {T.PHONE: 2, T.EMAIL: 1}
    stored = rows(db, b.id)
    assert [(c.type, c.value_normalized, c.is_primary) for c in stored] == [
        (T.PHONE, "+380671234567", True),
        (T.PHONE, "+380441234567", False),
        (T.EMAIL, "info@kava.ua", True),
    ]
    assert stored[0].value_raw == "067 123 45 67"
    assert stored[0].source == "website" and stored[0].source_url == "https://kava.ua/"
    assert stored[0].obtained_at is not None


def test_recollection_adds_nothing_and_overwrites_nothing(db):
    b = business(db)
    db.add(Contact(business_id=b.id, type=T.PHONE, value_raw="067 123 45 67",
                   value_normalized="+380671234567", source="osm", source_url="osm://node/1",
                   obtained_at=OLD, verification_status="VERIFIED", verified_at=OLD,
                   is_primary=True))
    db.commit()

    for _ in range(2):
        stats = add_contacts(db, b.id, [found(T.PHONE, "+380671234567", raw="+380671234567")])
        db.commit()
        assert (stats.added, stats.known) == (0, 1)

    [row] = rows(db, b.id)
    assert (row.source, row.source_url, row.value_raw) == ("osm", "osm://node/1", "067 123 45 67")
    assert row.obtained_at.replace(tzinfo=timezone.utc) == OLD
    assert row.verification_status == "VERIFIED" and row.is_primary


def test_existing_primary_is_kept(db):
    b = business(db)
    add_contacts(db, b.id, [found(T.PHONE, "+380441234567", source="website")])
    add_contacts(db, b.id, [found(T.PHONE, "+380671234567", source="osm")])  # better source, later
    db.commit()
    assert [(c.value_normalized, c.is_primary) for c in rows(db, b.id)] == [
        ("+380441234567", True), ("+380671234567", False),
    ]


def test_primary_prefers_source_rank_when_none_is_set(db):
    b = business(db)
    add_contacts(db, b.id, [found(T.PHONE, "+380441234567", source="website"),
                            found(T.PHONE, "+380671234567", source="osm")])
    db.commit()
    primary = [c.value_normalized for c in rows(db, b.id) if c.is_primary]
    assert primary == ["+380671234567"]  # OSM value belongs to this very place


def test_ensure_primary_fixes_several_primaries(db):
    b = business(db)
    for value, source in (("+380441234567", "website"), ("+380671234567", "osm")):
        db.add(Contact(business_id=b.id, type=T.PHONE, value_raw=value, value_normalized=value,
                       source=source, is_primary=True))
    db.flush()
    assert ensure_primary(db, b.id) == 1
    assert [c.is_primary for c in rows(db, b.id)] == [False, True]
    assert ensure_primary(db, b.id) == 0


def test_invalid_values_are_not_stored(db):
    b = business(db)
    stats = add_contacts(db, b.id, [found("FAX", "+380671234567"), found(T.EMAIL, ""),
                                    found(T.OTHER, "https://x.com/" + "a" * 600)])
    assert (stats.added, stats.invalid) == (0, 3)
    assert rows(db, b.id) == []


def test_long_raw_and_url_are_trimmed(db):
    b = business(db)
    add_contacts(db, b.id, [found(T.EMAIL, "info@kava.ua", raw="x" * 900,
                                  url="https://kava.ua/" + "p" * 900)])
    db.commit()
    [row] = rows(db, b.id)
    assert len(row.value_raw) == 500 and len(row.source_url) == 500


def test_main_contact(db):
    b = business(db)
    assert main_contact(db, b.id) is None
    add_contacts(db, b.id, [found(T.INSTAGRAM, "https://www.instagram.com/kava"),
                            found(T.EMAIL, "info@kava.ua")])
    assert main_contact(db, b.id).type == T.EMAIL
    add_contacts(db, b.id, [found(T.PHONE, "+380671234567")])
    assert main_contact(db, b.id).value_normalized == "+380671234567"


def test_merge_keeps_one_primary_per_type(db):
    keep, drop = business(db, "Кава"), business(db, "Кава 2")
    add_contacts(db, keep.id, [found(T.EMAIL, "a@kava.ua", source="website")])
    add_contacts(db, drop.id, [found(T.EMAIL, "b@kava.ua", source="osm"),
                               found(T.PHONE, "+380671234567", source="osm")])
    db.commit()
    merge_businesses(db, keep=keep, drop=drop)
    db.commit()
    stored = rows(db, keep.id)
    primaries = sorted((c.type, c.value_normalized) for c in stored if c.is_primary)
    assert primaries == [(T.EMAIL, "b@kava.ua"), (T.PHONE, "+380671234567")]
