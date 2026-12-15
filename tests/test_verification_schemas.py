from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.models import Business, WebsiteCheck, WebsiteCheckEvidence
from app.models.verification import (
    CheckStep,
    CheckTrigger,
    EvidenceClassification,
    WebsiteStatus,
)
from app.schemas import verification as schemas
from app.schemas.verification import (
    BusinessWebsiteState,
    ManualWebsiteDecision,
    VerificationJobCreate,
    WebsiteCheckDetail,
    WebsiteCheckOut,
    clean_http_url,
)


def test_literals_match_model_constants():
    assert set(schemas.WebsiteStatusValue.__args__) == set(WebsiteStatus.ALL)
    assert set(schemas.CheckTriggerValue.__args__) == set(CheckTrigger.ALL)
    assert set(schemas.CheckStepValue.__args__) == set(CheckStep.ALL)
    assert set(schemas.ClassificationValue.__args__) == set(EvidenceClassification.ALL)


def test_check_detail_from_orm(db):
    business = Business(name="Кава", name_normalized="кава", website_status="UNCERTAIN")
    db.add(business)
    db.flush()
    check = WebsiteCheck(business_id=business.id, status=WebsiteStatus.UNCERTAIN,
                         confidence=0.4, found_urls=["https://kava.ua"],
                         finished_at=datetime.now(timezone.utc))
    check.evidence.append(WebsiteCheckEvidence(
        step=CheckStep.DOMAIN_PROBE, url="https://kava.ua", http_status=200,
        matches={"name": True}, classification=EvidenceClassification.OWN_SITE,
    ))
    db.add(check)
    db.commit()

    detail = WebsiteCheckDetail.model_validate(check)
    assert detail.status == "UNCERTAIN"
    assert detail.triggered_by == "AUTO"
    assert detail.evidence[0].http_status == 200
    assert detail.evidence[0].matches == {"name": True}
    assert detail.evidence[0].check_id == check.id

    short = WebsiteCheckOut.model_validate(check)
    assert "evidence" not in short.model_dump()

    state = BusinessWebsiteState.model_validate(business)
    assert state.website_status == "UNCERTAIN"
    assert state.website_checked_at is None


def test_job_create_deduplicates_and_validates():
    assert VerificationJobCreate(business_ids=[3, 1, 3]).business_ids == [3, 1]
    assert VerificationJobCreate(business_ids=[1]).recheck is False
    with pytest.raises(ValidationError):
        VerificationJobCreate(business_ids=[])
    with pytest.raises(ValidationError):
        VerificationJobCreate(business_ids=[0])
    with pytest.raises(ValidationError):
        VerificationJobCreate(business_ids=list(range(1, schemas.MAX_BATCH_BUSINESSES + 2)))


def test_manual_no_website():
    decision = ManualWebsiteDecision(decision="NO_WEBSITE", url="https://ignored.ua",
                                     note="  Подзвонив, сайту немає  ")
    assert decision.url is None
    assert decision.note == "Подзвонив, сайту немає"
    assert decision.status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE


def test_manual_has_website_requires_url():
    decision = ManualWebsiteDecision(decision="HAS_WEBSITE", url="kava.ua")
    assert decision.url == "https://kava.ua"
    assert decision.status == WebsiteStatus.WEBSITE_FOUND
    with pytest.raises(ValidationError):
        ManualWebsiteDecision(decision="HAS_WEBSITE")
    with pytest.raises(ValidationError):
        ManualWebsiteDecision(decision="HAS_WEBSITE", url="   ")
    with pytest.raises(ValidationError):
        ManualWebsiteDecision(decision="MAYBE")


@pytest.mark.parametrize("value, expected", [
    ("kava.ua", "https://kava.ua"),
    ("http://kava.ua/menu", "http://kava.ua/menu"),
    ("  https://kava.com.ua  ", "https://kava.com.ua"),
])
def test_clean_http_url_accepts(value, expected):
    assert clean_http_url(value) == expected


@pytest.mark.parametrize("value", [
    "", "javascript:alert(1)", "ftp://kava.ua", "mailto:a@kava.ua", "https://localhost",
    "https://user:pass@kava.ua", "https://kava .ua", "https://" + "a" * 1000 + ".ua",
])
def test_clean_http_url_rejects(value):
    with pytest.raises(ValueError):
        clean_http_url(value)

