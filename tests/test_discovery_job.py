import threading

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import Business, BusinessSource, GeoPlace, Job, JobEvent
from app.models.job import JobStatus
from app.services.discovery.jobs import create_discovery_job
from tests.discovery_data import FakeSource, category, make_geography, raw, run_claimed

PHONE = "+380671234567"


def make_job(db, places, slugs=("cafe",), keys=("lviv",)):
    return create_discovery_job(
        db, place_ids=[places[k].id for k in keys],
        category_ids=[category(db, s).id for s in slugs], all_ukraine=False,
        settings=get_settings(),
    )


def live_count(db):
    return db.scalar(select(func.count(Business.id)).where(Business.is_deleted.is_(False)))


def test_job_finds_unique_businesses(db):
    places = make_geography(db)
    job = make_job(db, places, slugs=("cafe", "restaurant"), keys=("lviv", "yavoriv"))
    assert job.progress_total == 4

    source = FakeSource({
        ("Львів", "cafe"): [raw(1, "Кава", phone=PHONE), raw(2, "Чай", lat=49.9)],
        ("Львів", "restaurant"): [raw(3, "Бачевських", lat=49.95)],
        ("Яворів", "cafe"): [raw(1, "Кава", phone=PHONE)],  # same OSM object again
    })
    assert run_claimed(job.id, source) == JobStatus.COMPLETED
    db.expire_all()
    job = db.get(Job, job.id)
    assert (job.progress_done, job.found_count, job.processed_count) == (4, 3, 4)
    assert live_count(db) == 3
    assert source.closed
    # The area match is cached on the place.
    assert db.get(GeoPlace, places["lviv"].id).osm_ref == f"relation:{places['lviv'].id}"


def test_rerunning_the_same_search_creates_no_duplicates(db):
    places = make_geography(db)
    results = {("Львів", "cafe"): [raw(1, "Кава"), raw(2, "Чай", lat=49.9)]}
    first = make_job(db, places)
    run_claimed(first.id, FakeSource(results))
    second = make_job(db, places)
    run_claimed(second.id, FakeSource(results))
    db.expire_all()
    assert live_count(db) == 2
    assert db.get(Job, second.id).found_count == 0
    sources = db.scalars(select(BusinessSource)).all()
    assert {s.job_id for s in sources} == {second.id}


def test_interrupted_job_resumes_without_repeating_finished_units(db):
    places = make_geography(db)
    job = make_job(db, places, slugs=("cafe", "restaurant", "hotel"))
    results = {
        ("Львів", "cafe"): [raw(1, "Кава")],
        ("Львів", "restaurant"): [raw(2, "Ресторан", lat=49.9)],
        ("Львів", "hotel"): [raw(3, "Готель", lat=49.95)],
    }
    stop = threading.Event()
    first = FakeSource(results, on_search=lambda n: stop.set() if n == 2 else None)
    assert run_claimed(job.id, first, stop) == JobStatus.QUEUED
    db.expire_all()
    assert db.get(Job, job.id).cursor["next"] == 2

    second = FakeSource(results)
    assert run_claimed(job.id, second) == JobStatus.COMPLETED
    assert second.calls == [("Львів", "hotel")]
    db.expire_all()
    assert live_count(db) == 3
    assert db.get(Job, job.id).found_count == 3


def test_failed_unit_does_not_stop_the_job(db):
    places = make_geography(db)
    job = make_job(db, places, keys=("lviv", "yavoriv"))
    source = FakeSource({("Яворів", "cafe"): [raw(5, "Кава Яворів")]}, fail_codes={"Львів"})
    assert run_claimed(job.id, source) == JobStatus.COMPLETED
    db.expire_all()
    job = db.get(Job, job.id)
    assert (job.error_count, job.found_count) == (1, 1)
    levels = db.scalars(select(JobEvent.level).where(JobEvent.job_id == job.id)).all()
    assert "ERROR" in levels


def test_job_fails_when_every_unit_fails(db):
    places = make_geography(db)
    job = make_job(db, places)
    assert run_claimed(job.id, FakeSource(unknown_codes={"UA46000000000000002"})) == JobStatus.FAILED
    db.expire_all()
    assert "Жоден запит" in db.get(Job, job.id).error_message


def test_auto_merge_counts_as_duplicate(db):
    places = make_geography(db)
    job = make_job(db, places)
    source = FakeSource({("Львів", "cafe"): [
        raw(1, "Кава Хаус", phone=PHONE),
        raw(2, "Кава Хаус", kind="way", lat=49.8401, phone=PHONE),
    ]})
    run_claimed(job.id, source)
    db.expire_all()
    job = db.get(Job, job.id)
    assert (job.found_count, job.duplicate_count) == (1, 1)
    assert live_count(db) == 1


def test_all_ukraine_plans_one_unit_per_region(db):
    make_geography(db)
    job = create_discovery_job(
        db, place_ids=[], category_ids=[category(db, "cafe").id], all_ukraine=True,
        settings=get_settings(),
    )
    assert job.progress_total == 2  # Львівська + Київ (level 1)

