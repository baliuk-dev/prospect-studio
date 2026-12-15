"""VERIFICATION job: check + contacts per business, resume, errors, idempotency. No network."""
import threading

import httpx
import pytest
from sqlalchemy import func, select

from app.core.errors import ValidationAppError
from app.database.session import get_session_factory
from app.models import Business, Contact, Job, JobEvent, WebsiteCheck
from app.models.business import ContactType as T
from app.models.job import JobStatus, JobType
from app.models.verification import CheckTrigger, WebsiteStatus
from app.services.verification import service as verification
from app.services.verification.jobs import create_verification_job
from app.services.verification.orchestrator import process_business
from app.workers import queue
from app.workers.registry import default_handlers
from tests.verification_fakes import FakeResolver, FakeWeb
from tests.verification_jobs_data import (
    add_business,
    fake_handler,
    kava_site,
    run_claimed,
)


@pytest.fixture()
def web():
    return FakeWeb()


@pytest.fixture()
def dns():
    return FakeResolver()


def contacts(db, business_id):
    db.expire_all()
    return db.scalars(select(Contact).where(Contact.business_id == business_id)
                      .order_by(Contact.id)).all()


def checks(db, business_id):
    db.expire_all()
    return db.scalars(select(WebsiteCheck).where(WebsiteCheck.business_id == business_id)
                      .order_by(WebsiteCheck.id)).all()


def job_of(db, job_id) -> Job:
    db.expire_all()
    return db.get(Job, job_id)


def events(db, job_id) -> list[JobEvent]:
    return db.scalars(select(JobEvent).where(JobEvent.job_id == job_id)
                      .order_by(JobEvent.id)).all()


def test_registry_has_verification_handler():
    assert set(default_handlers()) == {JobType.DISCOVERY, JobType.VERIFICATION}


def test_job_checks_sites_then_collects_contacts(db, web, dns):
    kava_site(web, dns)
    found = add_business(db, tags={"website": "https://kava.ua", "contact:instagram": "kava.lviv"})
    unknown = add_business(db, "Шиномонтаж Колесо", phone="+380501112233")
    job = create_verification_job(db, business_ids=[found.id, unknown.id])
    assert job.type == JobType.VERIFICATION and job.progress_total == 2
    assert job.title == "Перевірка сайтів: 2 бізнеси"

    assert run_claimed(job.id, fake_handler(web, dns)) == JobStatus.COMPLETED
    job = job_of(db, job.id)
    counters = (job.progress_done, job.found_count, job.processed_count, job.error_count)
    assert counters == (2, 1, 2, 0)
    stats = job.cursor["stats"]
    assert stats["checked"] == 2 and stats["WEBSITE_FOUND"] == 1 and stats["UNCERTAIN"] == 1
    # Instagram from OSM tags + 4 values from the home page and the linked "Контакти" page.
    assert stats["sites_read"] == 1 and stats["contacts_added"] == 5

    [check] = checks(db, found.id)
    assert check.job_id == job.id and check.status == WebsiteStatus.WEBSITE_FOUND
    assert check.triggered_by == CheckTrigger.AUTO
    stored = {(c.type, c.value_normalized, c.source) for c in contacts(db, found.id)}
    assert stored == {
        (T.PHONE, "+380671234567", "osm"),
        (T.INSTAGRAM, "https://www.instagram.com/kava.lviv", "osm"),
        (T.PHONE, "+380441234567", "website"),
        (T.EMAIL, "info@kava.ua", "website"),
        (T.TELEGRAM, "https://t.me/kava_vn", "website"),
        (T.EMAIL, "hello@kava.ua", "website"),
    }
    # The business without a confirmed site: only stored sources, its site is never read.
    assert [c.source for c in contacts(db, unknown.id)] == ["osm"]
    assert checks(db, unknown.id)[0].status == WebsiteStatus.UNCERTAIN
    # Social networks are never fetched: only the business's own host was requested.
    assert set(web.hosts_requested()) == {"kava.ua"}
    messages = [e.message for e in events(db, job.id)]
    assert any("сайт знайдено https://kava.ua/" in m and "контакти: нових 5" in m for m in messages)


def test_repeated_job_adds_no_duplicates(db, web, dns):
    kava_site(web, dns)
    business = add_business(db, tags={"website": "https://kava.ua"})
    first = create_verification_job(db, business_ids=[business.id])
    run_claimed(first.id, fake_handler(web, dns))
    before = [(c.id, c.type, c.value_normalized, c.is_primary) for c in contacts(db, business.id)]

    second = create_verification_job(db, business_ids=[business.id], recheck=True)
    assert second.title.endswith("· повторно")
    assert run_claimed(second.id, fake_handler(web, dns)) == JobStatus.COMPLETED
    after = [(c.id, c.type, c.value_normalized, c.is_primary) for c in contacts(db, business.id)]
    assert after == before
    stats = job_of(db, second.id).cursor["stats"]
    assert stats.get("contacts_added", 0) == 0 and stats["contacts_known"] == len(before)
    history = checks(db, business.id)
    assert [c.triggered_by for c in history] == [CheckTrigger.AUTO, CheckTrigger.RECHECK]


def test_known_status_is_not_rechecked_but_contacts_are_collected(db, web, dns):
    kava_site(web, dns)
    business = add_business(db, status=WebsiteStatus.WEBSITE_FOUND, selected="https://kava.ua/")
    job = create_verification_job(db, business_ids=[business.id])
    run_claimed(job.id, fake_handler(web, dns))

    assert len(checks(db, business.id)) == 1  # only the earlier check
    stats = job_of(db, job.id).cursor["stats"]
    assert stats["check_skipped"] == 1 and "checked" not in stats
    assert stats["contacts_added"] == 5
    assert "перевірку пропущено" in events(db, job.id)[-2].message


def test_manual_no_website_is_kept_and_site_is_not_read(db, web, dns):
    kava_site(web, dns)
    business = add_business(db, tags={"website": "https://kava.ua"},
                            status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE)
    job = create_verification_job(db, business_ids=[business.id], recheck=True)
    run_claimed(job.id, fake_handler(web, dns))

    db.expire_all()
    assert db.get(Business, business.id).website_status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
    [check] = checks(db, business.id)
    assert check.status == WebsiteStatus.WEBSITE_FOUND  # stored as history only
    assert verification.MANUAL_KEPT_NOTE in check.reason
    # Contacts: stored sources only. The site was fetched by the check, never for contacts.
    assert [c.source for c in contacts(db, business.id)] == ["osm"]
    assert "/kontakty" not in [r.url.path for r in web.requests]
    # The job reports what the check found and that the manual status was kept.
    assert job_of(db, job.id).found_count == 1
    assert "не змінила" in events(db, job.id)[-2].message


def test_manual_contacts_are_never_changed(db, web, dns):
    kava_site(web, dns)
    business = add_business(db, tags={"website": "https://kava.ua"}, phone=None)
    manual = Contact(business_id=business.id, type=T.PHONE, value_raw="067 123 45 67",
                     value_normalized="+380671234567", source="manual", is_primary=True,
                     verification_status="VERIFIED")
    db.add(manual)
    db.commit()
    manual_id = manual.id

    job = create_verification_job(db, business_ids=[business.id])
    run_claimed(job.id, fake_handler(web, dns))
    rows = {c.id: c for c in contacts(db, business.id)}
    kept = rows[manual_id]
    assert (kept.value_raw, kept.source, kept.verification_status, kept.is_primary) == \
        ("067 123 45 67", "manual", "VERIFIED", True)
    phones = [c for c in rows.values() if c.type == T.PHONE]
    assert [(c.value_normalized, c.is_primary) for c in phones] == [
        ("+380671234567", True), ("+380441234567", False)]


def raise_on(web, host, path, error):
    def handler(request):
        raise error
    web.route(host, path, handler)


def test_unreachable_sites_do_not_stop_the_job(db, web, dns):
    dns.add("kava.ua")
    raise_on(web, "kava.ua", "/robots.txt", httpx.ConnectTimeout("timed out"))
    raise_on(web, "kava.ua", "/", httpx.ConnectTimeout("timed out"))
    dns.add("dead.ua")
    raise_on(web, "dead.ua", "/robots.txt", httpx.ConnectError("refused"))
    raise_on(web, "dead.ua", "/", httpx.ConnectError("refused"))
    slow = add_business(db, tags={"website": "https://kava.ua"})
    dead = add_business(db, "Пекарня Хліб", tags={"website": "https://dead.ua"},
                        phone="+380501112233")
    # Confirmed earlier, unreachable now: contact collection reports it, nothing is invented.
    known = add_business(db, "Квіти Ромашка", status=WebsiteStatus.WEBSITE_FOUND,
                         selected="https://dead.ua/", phone="+380631112233")

    job = create_verification_job(db, business_ids=[slow.id, dead.id, known.id])
    assert run_claimed(job.id, fake_handler(web, dns)) == JobStatus.COMPLETED
    job = job_of(db, job.id)
    assert job.error_count == 0 and job.progress_done == 3
    assert checks(db, slow.id)[0].status == WebsiteStatus.UNCERTAIN       # timeout proves nothing
    assert checks(db, dead.id)[0].status == WebsiteStatus.WEBSITE_BROKEN
    assert job.cursor["stats"]["site_errors"] == 1
    for business in (slow, dead, known):
        assert [c.source for c in contacts(db, business.id)] == ["osm"]
    warning = [e for e in events(db, job.id) if e.level == "WARNING"]
    assert len(warning) == 1 and "Квіти Ромашка" in warning[0].message
    assert "сайт:" in warning[0].message


class CrashingEngine:
    """Wraps the real engine; crashes for the named businesses."""

    def __init__(self, engine, crash_names):
        self.engine = engine
        self.crash_names = set(crash_names)
        self.closed = False

    def run(self, facts):
        if facts.name in self.crash_names:
            raise RuntimeError("engine exploded")
        return self.engine.run(facts)

    def close(self):
        self.closed = True
        self.engine.close()


def test_engine_crash_is_counted_and_the_job_continues(db, web, dns):
    kava_site(web, dns)
    broken = add_business(db, "Аптека Здоров'я", phone="+380501112233")
    good = add_business(db, tags={"website": "https://kava.ua"})
    engines = []

    def wrapper(engine):
        engines.append(CrashingEngine(engine, {"Аптека Здоров'я"}))
        return engines[-1]

    job = create_verification_job(db, business_ids=[broken.id, good.id])
    assert run_claimed(job.id, fake_handler(web, dns, engine_wrapper=wrapper)) == \
        JobStatus.COMPLETED
    job = job_of(db, job.id)
    assert (job.error_count, job.found_count) == (1, 1)
    assert "RuntimeError" in checks(db, broken.id)[0].error_message
    db.expire_all()
    assert db.get(Business, broken.id).website_status is None  # nothing invented
    assert [c.source for c in contacts(db, broken.id)] == ["osm"]  # sources still collected
    assert engines and all(engine.closed for engine in engines)
    assert any(e.level == "ERROR" and "перевірка не вдалася" in e.message
               for e in events(db, job.id))


def test_job_fails_when_every_check_fails(db, web, dns):
    business = add_business(db, "Аптека Здоров'я")
    job = create_verification_job(db, business_ids=[business.id])
    handler = fake_handler(web, dns,
                           engine_wrapper=lambda e: CrashingEngine(e, {"Аптека Здоров'я"}))
    assert run_claimed(job.id, handler) == JobStatus.FAILED
    assert "Жодна перевірка не вдалася" in job_of(db, job.id).error_message


def test_pause_and_resume_continue_from_the_cursor(db, web, dns):
    kava_site(web, dns)
    ids = [add_business(db, f"Кав'ярня {n}", phone=f"+38067123450{n}").id for n in range(3)]
    job = create_verification_job(db, business_ids=ids)
    job_id = job.id

    class PausingEngine(CrashingEngine):
        def run(self, facts):
            with get_session_factory()() as other:
                queue.request_pause(other, job_id)
            return self.engine.run(facts)

    handler = fake_handler(web, dns, engine_wrapper=lambda e: PausingEngine(e, ()))
    assert run_claimed(job_id, handler) == JobStatus.PAUSED
    assert job_of(db, job_id).progress_done == 1

    queue.resume(db, job_id)
    assert run_claimed(job_id, fake_handler(web, dns)) == JobStatus.COMPLETED
    job = job_of(db, job_id)
    assert job.progress_done == 3 and job.processed_count == 3
    assert [len(checks(db, business_id)) for business_id in ids] == [1, 1, 1]
    assert job.cursor["stats"]["checked"] == 3


def test_interrupted_job_continues_after_restart(db, web, dns):
    kava_site(web, dns)
    ids = [add_business(db, f"Кав'ярня {n}", phone=f"+38067123450{n}").id for n in range(2)]
    job = create_verification_job(db, business_ids=ids)
    stop = threading.Event()

    class StoppingEngine(CrashingEngine):
        def run(self, facts):
            stop.set()  # the application is shutting down during the first business
            return self.engine.run(facts)

    handler = fake_handler(web, dns, engine_wrapper=lambda e: StoppingEngine(e, ()))
    assert run_claimed(job.id, handler, stop_event=stop) == JobStatus.QUEUED
    assert job_of(db, job.id).progress_done == 1  # the finished business is saved
    assert run_claimed(job.id, fake_handler(web, dns)) == JobStatus.COMPLETED
    assert [len(checks(db, business_id)) for business_id in ids] == [1, 1]


def test_cancel_keeps_saved_results(db, web, dns):
    kava_site(web, dns)
    ids = [add_business(db, f"Кав'ярня {n}", phone=f"+38067123450{n}").id for n in range(2)]
    job = create_verification_job(db, business_ids=ids)
    job_id = job.id

    class CancellingEngine(CrashingEngine):
        def run(self, facts):
            with get_session_factory()() as other:
                queue.request_cancel(other, job_id)
            return self.engine.run(facts)

    handler = fake_handler(web, dns, engine_wrapper=lambda e: CancellingEngine(e, ()))
    assert run_claimed(job_id, handler) == JobStatus.CANCELLED
    assert [len(checks(db, business_id)) for business_id in ids] == [1, 0]


def test_deleted_and_merged_businesses_are_skipped(db, web, dns):
    kept = add_business(db, "Кава на розі")
    gone = add_business(db, "Пекарня Хліб", phone="+380501112233")
    twin = add_business(db, "Кава на розі", phone="+380671234567")
    job = create_verification_job(db, business_ids=[kept.id, gone.id, twin.id])
    gone.is_deleted = True
    twin.merged_into_id = kept.id
    db.commit()

    assert run_claimed(job.id, fake_handler(web, dns)) == JobStatus.COMPLETED
    job = job_of(db, job.id)
    assert job.cursor["stats"]["skipped"] == 2 and job.cursor["stats"]["checked"] == 1
    assert len(checks(db, kept.id)) == 1
    assert checks(db, gone.id) == [] and checks(db, twin.id) == []
    warnings = [e.message for e in events(db, job.id) if e.level == "WARNING"]
    assert any("видалено" in m for m in warnings) and any("дублікат" in m for m in warnings)


def test_create_job_validates_and_follows_merges(db):
    kept = add_business(db, "Кава на розі")
    twin = add_business(db, "Кава на розі")
    twin.merged_into_id = kept.id
    gone = add_business(db, "Пекарня Хліб")
    gone.is_deleted = True
    db.commit()

    job = create_verification_job(db, business_ids=[twin.id, kept.id], collect_contacts=False)
    assert job.payload == {"business_ids": [kept.id], "recheck": False,
                           "collect_contacts": False}
    assert job.title == "Перевірка сайтів: Кава на розі · без контактів"
    with pytest.raises(ValidationAppError) as error:
        create_verification_job(db, business_ids=[kept.id, gone.id, 999999])
    assert error.value.details == {"business_ids": [gone.id, 999999]}


def test_job_without_contact_collection(db, web, dns):
    kava_site(web, dns)
    business = add_business(db, tags={"website": "https://kava.ua"})
    job = create_verification_job(db, business_ids=[business.id], collect_contacts=False)
    run_claimed(job.id, fake_handler(web, dns))
    assert [c.source for c in contacts(db, business.id)] == ["osm"]
    assert "/kontakty" not in [r.url.path for r in web.requests]
    assert job_of(db, job.id).found_count == 1


def test_manual_website_is_used_by_later_checks(db, web, dns):
    kava_site(web, dns, host="kava-vn.com.ua")
    business = add_business(db)  # the source has no website
    verification.set_manual_decision(db, business.id, status=WebsiteStatus.WEBSITE_FOUND,
                                     url="https://kava-vn.com.ua", note="Сайт на вивісці")
    facts = verification.facts_from_business(db, business)
    assert ("https://kava-vn.com.ua", "manual", "manual_decision") in facts.source_urls

    job = create_verification_job(db, business_ids=[business.id], recheck=True)
    run_claimed(job.id, fake_handler(web, dns))
    history = checks(db, business.id)
    assert [c.triggered_by for c in history] == [CheckTrigger.MANUAL, CheckTrigger.RECHECK]
    assert history[-1].status == WebsiteStatus.WEBSITE_FOUND
    assert history[-1].selected_url == "https://kava-vn.com.ua/"
    assert any(c.source == "website" for c in contacts(db, business.id))


def test_set_manual_decision(db):
    business = add_business(db, tags={"website": "https://kava.ua"})
    check = verification.set_manual_decision(
        db, business.id, status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, url="https://x.ua",
        note="Дзвонили, сайту немає")
    assert (check.triggered_by, check.status, check.confidence, check.selected_url) == \
        (CheckTrigger.MANUAL, WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, 1.0, None)
    assert check.reason == "Вручну: власного сайту немає. Нотатка: Дзвонили, сайту немає"
    assert [(e.step, e.source, e.snippet) for e in check.evidence] == \
        [("MANUAL", "manual", "Дзвонили, сайту немає")]
    db.refresh(business)
    assert business.website_status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
    assert business.website_url == "https://kava.ua"  # the source value is not touched
    assert verification.manual_website(db, business.id) is None
    with pytest.raises(verification.VerificationError):
        verification.set_manual_decision(db, business.id, status=WebsiteStatus.UNCERTAIN)
    with pytest.raises(verification.VerificationError):
        verification.set_manual_decision(db, business.id, status=WebsiteStatus.WEBSITE_FOUND)


def test_process_business_reports_missing(db, web, dns):
    from app.services.contacts.factory import build_collector
    from app.services.verification.factory import build_engine

    engine = build_engine(transport=web.transport, resolver=dns, sleep=lambda s: None)
    collector = build_collector(transport=web.transport, resolver=dns, sleep=lambda s: None)
    try:
        outcome = process_business(db, 424242, engine, collector, recheck=False)
    finally:
        engine.close()
        collector.close()
    assert outcome.skipped == "бізнес не знайдено"
    assert db.scalar(select(func.count(WebsiteCheck.id))) == 0


@pytest.mark.parametrize("count, text", [(1, "1 бізнес"), (3, "3 бізнеси"), (5, "5 бізнесів"),
                                         (11, "11 бізнесів"), (21, "21 бізнес"),
                                         (112, "112 бізнесів"), (1004, "1004 бізнеси")])
def test_businesses_word(count, text):
    from app.services.verification.jobs import businesses_word

    assert businesses_word(count) == text
