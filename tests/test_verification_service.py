import pytest
from sqlalchemy import select

from app.models import Business, BusinessSource, Contact, WebsiteCheck, WebsiteCheckEvidence
from app.models.business import ContactType
from app.models.verification import CheckTrigger, WebsiteStatus
from app.services.verification import service
from app.services.verification.factory import build_engine
from app.services.verification.pipeline import VerificationOutcome
from tests.test_verification_pipeline import OWN_PAGE
from tests.verification_fakes import FakeResolver, FakeWeb


def add_business(db, *, website=None, tags=None, status=None, phone="+380671234567", **kwargs):
    business = Business(name="Кава на розі", name_normalized="кава на розі", city_name="Вінниця",
                        address="вулиця Соборна, 15", website_url=website,
                        website_status=status, **kwargs)
    db.add(business)
    db.flush()
    db.add(BusinessSource(business_id=business.id, source="osm", source_id=f"node/{business.id}",
                          raw={"type": "node", "id": business.id, "tags": tags or {}}))
    if phone:
        db.add(Contact(business_id=business.id, type=ContactType.PHONE, value_raw=phone,
                       value_normalized=phone, source="osm"))
    db.commit()
    return business


@pytest.fixture()
def web():
    return FakeWeb()


@pytest.fixture()
def dns():
    return FakeResolver()


@pytest.fixture()
def engine(migrated_env, web, dns):
    eng = build_engine(transport=web.transport, resolver=dns, sleep=lambda s: None)
    yield eng
    eng.close()


def test_facts_from_business(db):
    business = add_business(db, website="https://kava.ua",
                            tags={"website": "kava.ua", "contact:url": "https://t.me/kava"})
    facts = service.facts_from_business(db, business)
    assert facts.name == "Кава на розі" and facts.city == "Вінниця"
    assert facts.phones == ("+380671234567",)
    # business.website_url duplicates the tag (same host), so it is not added twice.
    assert facts.source_urls == (("kava.ua", "osm", "website"),
                                 ("https://t.me/kava", "osm", "contact:url"))


def test_run_check_stores_check_evidence_and_summary(db, engine, web, dns):
    dns.add("kava.ua")
    web.page("kava.ua", "/", html=OWN_PAGE)
    business = add_business(db, website="https://kava.ua", tags={"website": "https://kava.ua"})

    check = service.run_check(db, business.id, engine)
    assert check.status == WebsiteStatus.WEBSITE_FOUND
    assert check.finished_at is not None and check.error_message is None
    assert check.selected_url == "https://kava.ua/"
    assert check.checked_domains == ["kava.ua"]
    assert check.triggered_by == CheckTrigger.AUTO
    assert [e.step for e in check.evidence] == ["DOMAIN_PROBE"]
    probe = [e for e in check.evidence if e.step == "DOMAIN_PROBE"][0]
    assert probe.http_status == 200 and probe.matches["phone"] is True
    assert probe.redirect_chain == [{"url": "https://kava.ua/", "status": 200}]

    db.refresh(business)
    assert business.website_status == WebsiteStatus.WEBSITE_FOUND
    assert business.website_confidence == check.confidence
    assert business.website_checked_at is not None
    assert business.website_url == "https://kava.ua"  # source value is not overwritten


def test_recheck_adds_a_new_check(db, engine, web, dns):
    business = add_business(db, website="https://kava.ua", tags={"website": "https://kava.ua"})
    first = service.run_check(db, business.id, engine)
    assert first.status == WebsiteStatus.WEBSITE_BROKEN

    dns.add("kava.ua")
    web.page("kava.ua", "/", html=OWN_PAGE)
    second = service.run_check(db, business.id, engine, trigger=CheckTrigger.RECHECK)
    assert second.id != first.id and second.status == WebsiteStatus.WEBSITE_FOUND

    checks = db.scalars(select(WebsiteCheck).where(WebsiteCheck.business_id == business.id)
                        .order_by(WebsiteCheck.id)).all()
    assert [c.status for c in checks] == [WebsiteStatus.WEBSITE_BROKEN, WebsiteStatus.WEBSITE_FOUND]
    assert [c.triggered_by for c in checks] == ["AUTO", "RECHECK"]
    db.refresh(first)
    assert first.status == WebsiteStatus.WEBSITE_BROKEN  # history is not rewritten
    db.refresh(business)
    assert business.website_status == WebsiteStatus.WEBSITE_FOUND


def test_manual_no_website_is_never_overwritten(db, engine, web, dns):
    dns.add("kava.ua")
    web.page("kava.ua", "/", html=OWN_PAGE)
    business = add_business(db, tags={"website": "https://kava.ua"},
                            status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE,
                            website_confidence=1.0)
    check = service.run_check(db, business.id, engine)
    assert check.status == WebsiteStatus.WEBSITE_FOUND           # stored as history
    assert service.MANUAL_KEPT_NOTE in check.reason
    db.refresh(business)
    assert business.website_status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
    assert business.website_confidence == 1.0
    assert business.website_checked_at is None


def test_manual_decision_made_during_a_check_wins(db, migrated_env):
    business = add_business(db)

    class Engine:
        def run(self, facts):
            # A person confirms "no website" while the network work is in progress.
            db.execute(Business.__table__.update().where(Business.id == facts.business_id)
                       .values(website_status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE))
            db.commit()
            return VerificationOutcome(WebsiteStatus.WEBSITE_NOT_FOUND, 0.7, "test", None, [], [])

    check = service.run_check(db, business.id, Engine())
    assert check.status == WebsiteStatus.WEBSITE_NOT_FOUND
    db.refresh(business)
    assert business.website_status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE


def test_engine_failure_is_stored(db, migrated_env):
    business = add_business(db)

    class Broken:
        def run(self, facts):
            raise RuntimeError("boom")

    check = service.run_check(db, business.id, Broken())
    assert check.finished_at is not None and check.status is None
    assert "boom" in check.error_message
    db.refresh(business)
    assert business.website_status is None


def test_no_website_without_provider_is_uncertain(db, engine, web, dns):
    business = add_business(db)
    check = service.run_check(db, business.id, engine)
    assert check.status == WebsiteStatus.UNCERTAIN
    assert web.requests == []  # guessed domains did not resolve: nothing was fetched
    assert db.scalars(select(WebsiteCheckEvidence)
                      .where(WebsiteCheckEvidence.check_id == check.id)).all()


def test_deleted_or_merged_business_is_refused(db, engine):
    deleted = add_business(db, is_deleted=True)
    with pytest.raises(service.VerificationError):
        service.run_check(db, deleted.id, engine)
    target = add_business(db)
    merged = add_business(db, merged_into_id=target.id)
    with pytest.raises(service.VerificationError):
        service.run_check(db, merged.id, engine)
    with pytest.raises(service.VerificationError):
        service.run_check(db, 999999, engine)
    assert db.scalars(select(WebsiteCheck)).all() == []


def test_job_id_is_stored(db, engine):
    from app.models import Job

    job = Job(type="VERIFICATION")
    db.add(job)
    db.commit()
    business = add_business(db)
    check = service.run_check(db, business.id, engine, job_id=job.id)
    assert check.job_id == job.id


def test_build_engine_uses_settings(migrated_env, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("VERIFICATION_MAX_REDIRECTS", "2")
    monkeypatch.setenv("VERIFICATION_GUESS_TLDS", "ua, .com.ua")
    monkeypatch.setenv("VERIFICATION_ALLOWED_PORTS", "443,abc,99999")
    monkeypatch.setenv("VERIFICATION_EXTRA_DIRECTORY_DOMAINS", "visit.vn.ua")
    get_settings.cache_clear()
    eng = build_engine(resolver=FakeResolver(), transport=FakeWeb().transport)
    try:
        assert eng.fetcher.max_redirects == 2
        assert eng.guess_tlds == ("ua", "com.ua")
        assert eng.fetcher.allowed_ports == frozenset({443})
        assert eng.classifier.classify("https://visit.vn.ua/") == "DIRECTORY"
        assert eng.search.available is False
    finally:
        eng.close()
        get_settings.cache_clear()

