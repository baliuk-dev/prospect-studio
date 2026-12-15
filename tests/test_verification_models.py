from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import Business, Contact, Job, WebsiteCheck, WebsiteCheckEvidence
from app.models.business import ContactType
from app.models.job import JobType
from app.models.verification import (
    CheckStep,
    CheckTrigger,
    EvidenceClassification,
    WebsiteStatus,
)


def make_business(db, name="Кава на розі", **kwargs) -> Business:
    business = Business(name=name, name_normalized=name.lower(), **kwargs)
    db.add(business)
    db.flush()
    return business


def test_new_business_is_not_checked_yet(db):
    business = make_business(db, website_url="https://kava.ua")
    db.commit()
    db.refresh(business)
    assert business.website_status is None
    assert business.website_confidence is None
    assert business.website_checked_at is None
    assert business.website_checks == []


def test_check_with_evidence_roundtrip(db):
    business = make_business(db)
    check = WebsiteCheck(business_id=business.id, triggered_by=CheckTrigger.AUTO)
    check.evidence.append(WebsiteCheckEvidence(
        step=CheckStep.SOURCE_FIELDS, source="osm", url="https://kava.ua",
        classification=EvidenceClassification.OWN_SITE,
    ))
    check.evidence.append(WebsiteCheckEvidence(
        step=CheckStep.DOMAIN_PROBE, url="http://kava.ua", final_url="https://kava.ua/",
        http_status=200, redirect_chain=[{"url": "http://kava.ua", "status": 301}],
        matches={"name": True, "phone": False, "address": None},
        snippet="Кава на розі — кав'ярня у Вінниці",
    ))
    db.add(check)
    db.commit()

    assert check.started_at is not None
    assert check.is_finished is False
    assert check.status is None

    check.status = WebsiteStatus.WEBSITE_FOUND
    check.confidence = 0.92
    check.reason = "Назва й телефон збігаються на сторінці"
    check.selected_url = "https://kava.ua/"
    check.found_urls = ["https://kava.ua/"]
    check.checked_domains = ["kava.ua"]
    check.finished_at = datetime.now(timezone.utc)
    db.commit()
    db.expire_all()

    loaded = db.get(WebsiteCheck, check.id)
    assert loaded.is_finished
    assert loaded.business.id == business.id
    assert [e.step for e in loaded.evidence] == [CheckStep.SOURCE_FIELDS, CheckStep.DOMAIN_PROBE]
    probe = loaded.evidence[1]
    assert probe.check.id == loaded.id
    assert probe.redirect_chain == [{"url": "http://kava.ua", "status": 301}]
    assert probe.matches == {"name": True, "phone": False, "address": None}
    assert probe.created_at is not None
    assert loaded.found_urls == ["https://kava.ua/"]


def test_recheck_adds_history_instead_of_overwriting(db):
    business = make_business(db)
    db.add(WebsiteCheck(business_id=business.id, triggered_by=CheckTrigger.AUTO,
                        status=WebsiteStatus.UNCERTAIN))
    db.add(WebsiteCheck(business_id=business.id, triggered_by=CheckTrigger.RECHECK,
                        status=WebsiteStatus.WEBSITE_NOT_FOUND))
    db.commit()
    db.refresh(business)
    assert [c.status for c in business.website_checks] == [
        WebsiteStatus.UNCERTAIN, WebsiteStatus.WEBSITE_NOT_FOUND]


def test_deleting_business_cascades_to_checks_and_evidence(db):
    business = make_business(db)
    check = WebsiteCheck(business_id=business.id)
    check.evidence.append(WebsiteCheckEvidence(step=CheckStep.SEARCH_NAME, query="Кава"))
    db.add(check)
    db.commit()

    db.delete(business)
    db.commit()
    assert db.scalars(select(WebsiteCheck)).all() == []
    assert db.scalars(select(WebsiteCheckEvidence)).all() == []


def test_deleting_check_removes_its_evidence_only(db):
    business = make_business(db)
    first = WebsiteCheck(business_id=business.id)
    first.evidence.append(WebsiteCheckEvidence(step=CheckStep.SEARCH_NAME))
    second = WebsiteCheck(business_id=business.id)
    second.evidence.append(WebsiteCheckEvidence(step=CheckStep.SEARCH_NAME_CITY))
    db.add_all([first, second])
    db.commit()

    db.delete(first)
    db.commit()
    remaining = db.scalars(select(WebsiteCheckEvidence)).all()
    assert [e.step for e in remaining] == [CheckStep.SEARCH_NAME_CITY]


def test_deleting_job_keeps_check(db):
    business = make_business(db)
    job = Job(type=JobType.VERIFICATION)
    db.add(job)
    db.flush()
    check = WebsiteCheck(business_id=business.id, job_id=job.id)
    db.add(check)
    db.commit()

    db.delete(job)
    db.commit()
    db.expire_all()
    assert db.get(WebsiteCheck, check.id).job_id is None


def test_check_requires_existing_business(db):
    db.add(WebsiteCheck(business_id=999999))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_evidence_requires_existing_check(db):
    db.add(WebsiteCheckEvidence(check_id=999999, step=CheckStep.SEARCH_NAME))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_business_summary_and_contacts_coexist(db):
    business = make_business(db, website_status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE,
                             website_confidence=1.0,
                             website_checked_at=datetime.now(timezone.utc))
    db.add(Contact(business_id=business.id, type=ContactType.PHONE, value_raw="0671234567",
                   value_normalized="+380671234567", source="osm"))
    db.commit()
    db.expire_all()
    loaded = db.get(Business, business.id)
    assert loaded.website_status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
    assert [c.value_normalized for c in loaded.contacts] == ["+380671234567"]
    assert db.scalars(
        select(Business).where(Business.website_status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE)
    ).all() == [loaded]


def test_status_constants():
    assert len(WebsiteStatus.ALL) == 5
    assert WebsiteStatus.MANUAL == (WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE,)
    assert set(CheckTrigger.ALL) == {"AUTO", "MANUAL", "RECHECK"}
    assert set(EvidenceClassification.ALL) == {"OWN_SITE", "SOCIAL", "DIRECTORY", "MAP", "OTHER"}
    assert all(len(value) <= 40 for value in WebsiteStatus.ALL + CheckStep.ALL)
    assert all(len(value) <= 20 for value in EvidenceClassification.ALL + CheckTrigger.ALL)

