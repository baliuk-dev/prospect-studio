from sqlalchemy import func, select

from app.models import Business, BusinessSource, Contact, DuplicateCandidate
from app.models.business import DuplicateStatus
from app.services.deduplication.matcher import Snapshot, compare, distance_m
from app.services.deduplication.normalize import name_key, normalize_name
from app.services.deduplication.service import resolve_merge, resolve_reject
from app.services.discovery.storage import store_batch
from tests.discovery_data import category, make_geography, raw

PHONE = "+380671234567"


def snap(i, name, lat=50.45, lon=30.52, phones=(), address=None):
    return Snapshot(i, name, lat, lon, address, frozenset(phones))


def test_normalize_name_drops_quotes_and_legal_forms():
    assert normalize_name('ТОВ «Кава Хаус»') == "кава хаус"
    assert normalize_name('ФОП Іваненко "Барбер"') == "іваненко барбер"
    assert name_key("Кава Хаус") == "kava khaus"
    assert name_key("«»") == ""


def test_distance():
    assert 1100 < distance_m(50.45, 30.52, 50.46, 30.52) < 1120


def test_phone_and_similar_name_auto_merge():
    result = compare(snap(1, 'ТОВ "Кава Хаус"', phones=[PHONE]),
                     snap(2, "Kava Khaus", 50.4501, phones=[PHONE]), max_distance_m=150)
    assert result.auto_merge
    assert {r["code"] for r in result.reasons} >= {"phone", "name"}


def test_same_name_alone_is_not_a_duplicate():
    result = compare(snap(1, "АТБ"), snap(2, "АТБ", 50.50, 30.60), max_distance_m=150)
    assert not result.is_candidate
    assert not result.auto_merge


def test_same_name_nearby_is_a_candidate_not_a_merge():
    result = compare(snap(1, "Кава"), snap(2, "Кава", 50.45005), max_distance_m=150)
    assert result.is_candidate
    assert not result.auto_merge


def test_shared_phone_with_different_name_is_only_a_candidate():
    result = compare(snap(1, "Кава", phones=[PHONE]), snap(2, "Шиномонтаж", phones=[PHONE]),
                     max_distance_m=150)
    assert result.is_candidate
    assert not result.auto_merge


def store(db, items, places, slug="cafe"):
    return store_batch(db, items, place=places["lviv"], region_name="Львівська",
                       category=category(db, slug), job_id=None, dedup_distance_m=150)


def test_store_batch_is_idempotent(db):
    places = make_geography(db)
    first = store(db, [raw(1, "Кава", phone=PHONE), raw(2, "Чай", lat=49.90)], places)
    db.commit()
    second = store(db, [raw(1, "Кава", phone=PHONE), raw(2, "Чай", lat=49.90)], places)
    db.commit()
    assert (first.created, first.updated) == (2, 0)
    assert (second.created, second.updated) == (0, 2)
    assert db.scalar(select(func.count(Business.id))) == 2
    assert db.scalar(select(func.count(BusinessSource.id))) == 2
    assert db.scalar(select(func.count(Contact.id))) == 1


def test_store_batch_auto_merges_node_and_building(db):
    places = make_geography(db)
    stats = store(db, [
        raw(1, "Кава Хаус", phone=PHONE),
        raw(2, 'ТОВ "Кава Хаус"', kind="way", lat=49.8401, phone="067 123 45 67",
            **{"contact:instagram": "kavahaus"}),
    ], places)
    db.commit()
    assert (stats.created, stats.merged) == (1, 1)
    live = db.scalars(select(Business).where(Business.is_deleted.is_(False))).all()
    assert len(live) == 1
    keep = live[0]
    assert {s.source_id for s in keep.sources} == {"node/1", "way/2"}
    assert {c.type for c in keep.contacts} == {"PHONE", "INSTAGRAM"}
    dropped = db.scalar(select(Business).where(Business.is_deleted.is_(True)))
    assert dropped.merged_into_id == keep.id


def test_refetching_a_merged_source_updates_the_live_business(db):
    places = make_geography(db)
    store(db, [raw(1, "Кава Хаус", phone=PHONE),
               raw(2, "Кава Хаус", kind="way", lat=49.8401, phone=PHONE)], places)
    db.commit()
    again = store(db, [raw(2, "Кава Хаус", kind="way", lat=49.8401, phone=PHONE)], places)
    db.commit()
    assert again.updated == 1
    assert db.scalar(select(func.count(Business.id)).where(Business.is_deleted.is_(False))) == 1


def test_candidates_and_manual_resolution(db):
    places = make_geography(db)
    stats = store(db, [raw(1, "Барбер"), raw(2, "Барбер", lat=49.84005),
                       raw(3, "Інший", lat=49.84007)], places)
    db.commit()
    assert stats.candidates == 1
    pair = db.scalar(select(DuplicateCandidate))
    assert pair.status == DuplicateStatus.PENDING
    assert pair.business_a_id < pair.business_b_id

    keep = resolve_merge(db, pair.id, keep_id=pair.business_b_id)
    assert keep.id == pair.business_b_id
    db.refresh(pair)
    assert pair.status == DuplicateStatus.MERGED
    assert db.get(Business, pair.business_a_id).is_deleted


def test_reject_keeps_both(db):
    places = make_geography(db)
    store(db, [raw(1, "Барбер"), raw(2, "Барбер", lat=49.84005)], places)
    db.commit()
    pair = db.scalar(select(DuplicateCandidate))
    resolve_reject(db, pair.id)
    assert db.get(DuplicateCandidate, pair.id).status == DuplicateStatus.REJECTED
    assert db.scalar(select(func.count(Business.id)).where(Business.is_deleted.is_(False))) == 2

