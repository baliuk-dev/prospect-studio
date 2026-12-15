"""Run a verification for one business and store the check, its evidence and the summary.

Network work happens outside any write transaction (short SQLite transactions):
 1. create the website_checks row (started) and commit;
 2. read the business facts, run the engine (HTTP/DNS);
 3. write evidence, result and business summary in one transaction.
MANUAL_CONFIRMED_NO_WEBSITE on the business is never overwritten: the check is
still stored as history, the summary update is skipped (conditional UPDATE, so a
manual decision made while the check was running also wins).

A person's decision (set_manual_decision) is stored the same way: a MANUAL check
with one MANUAL evidence row, plus the business summary. businesses.website_url is
never changed (it is the source value); a website given by a person is kept in the
check's selected_url and is checked again by later automatic re-checks.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models.business import Business, BusinessSource, Contact, ContactType
from app.models.verification import (
    CheckStep,
    CheckTrigger,
    EvidenceClassification,
    WebsiteCheck,
    WebsiteCheckEvidence,
    WebsiteStatus,
)
from app.services.verification.candidates import source_urls_from_tags
from app.services.verification.classify import site_host
from app.services.verification.matching import BusinessFacts
from app.services.verification.pipeline import VerificationEngine, VerificationOutcome

logger = logging.getLogger(__name__)

MANUAL_KEPT_NOTE = "Статус встановлено вручну, автоматична перевірка його не змінила"
MANUAL_SOURCE = "manual"
MANUAL_DECISIONS = (WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, WebsiteStatus.WEBSITE_FOUND)


class VerificationError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def manual_website(db: Session, business_id: int) -> Optional[str]:
    """The website a person gave in the latest manual decision, if that decision was "has one"."""
    check = db.scalar(
        select(WebsiteCheck)
        .where(WebsiteCheck.business_id == business_id,
               WebsiteCheck.triggered_by == CheckTrigger.MANUAL)
        .order_by(WebsiteCheck.id.desc())
        .limit(1)
    )
    if check is None or check.status != WebsiteStatus.WEBSITE_FOUND:
        return None
    return check.selected_url


def is_manual_status(db: Session, business: Business) -> bool:
    """The current status was set by a person (stage 12.4): MANUAL_CONFIRMED_NO_WEBSITE, or
    the latest finished check is a manual decision with the current status."""
    if business.website_status is None:
        return False
    if business.website_status in WebsiteStatus.MANUAL:
        return True
    latest = db.scalar(select(WebsiteCheck).where(
        WebsiteCheck.business_id == business.id, WebsiteCheck.finished_at.is_not(None))
        .order_by(WebsiteCheck.id.desc()).limit(1))
    return latest is not None and latest.triggered_by == CheckTrigger.MANUAL \
        and latest.status == business.website_status


def facts_from_business(db: Session, business: Business) -> BusinessFacts:
    phones = db.scalars(
        select(Contact.value_normalized)
        .where(Contact.business_id == business.id, Contact.type == ContactType.PHONE,
               Contact.deleted_at.is_(None))
        .order_by(Contact.is_primary.desc(), Contact.id)
    ).all()

    urls: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for source in db.scalars(
        select(BusinessSource).where(BusinessSource.business_id == business.id)
        .order_by(BusinessSource.id)
    ):
        tags = (source.raw or {}).get("tags") if isinstance(source.raw, dict) else None
        for url, key in source_urls_from_tags(tags or {}):
            if url.lower() not in seen:
                seen.add(url.lower())
                urls.append((url, source.source, key))
    hosts = {site_host(url) for url, _, _ in urls}
    if business.website_url and site_host(business.website_url) not in hosts:
        urls.append((business.website_url, "business", "website_url"))
        hosts.add(site_host(business.website_url))
    manual_url = manual_website(db, business.id)
    if manual_url and site_host(manual_url) not in hosts:
        urls.append((manual_url, MANUAL_SOURCE, "manual_decision"))

    return BusinessFacts(
        business_id=business.id,
        name=business.name,
        city=business.city_name,
        region=business.region_name,
        address=business.address,
        phones=tuple(dict.fromkeys(phones)),
        source_urls=tuple(urls),
    )


def start_check(db: Session, business_id: int, *, trigger: str = CheckTrigger.AUTO,
                job_id: Optional[int] = None) -> WebsiteCheck:
    business = db.get(Business, business_id)
    if business is None or business.is_deleted or business.merged_into_id is not None:
        raise VerificationError(f"Бізнес {business_id} не знайдено або злитий з іншим")
    if trigger not in CheckTrigger.ALL:
        raise VerificationError(f"Невідомий тригер {trigger}")
    check = WebsiteCheck(business_id=business_id, triggered_by=trigger, job_id=job_id)
    db.add(check)
    db.commit()
    return check


def save_outcome(db: Session, check: WebsiteCheck, outcome: VerificationOutcome) -> bool:
    """Store evidence and result; update the business summary unless it is manual.

    Returns True if the business summary was updated.
    """
    finished = _now()
    for record in outcome.evidence:
        check.evidence.append(WebsiteCheckEvidence(**record.__dict__))
    check.status = outcome.status
    check.confidence = outcome.confidence
    check.selected_url = outcome.selected_url
    check.found_urls = outcome.found_urls
    check.checked_domains = outcome.checked_domains
    check.finished_at = finished

    applied = db.execute(
        update(Business)
        .where(
            Business.id == check.business_id,
            or_(Business.website_status.is_(None),
                Business.website_status.not_in(WebsiteStatus.MANUAL)),
        )
        .values(website_status=outcome.status, website_confidence=outcome.confidence,
                website_checked_at=finished)
        .execution_options(synchronize_session=False)
    ).rowcount
    check.reason = outcome.reason if applied else f"{outcome.reason}. {MANUAL_KEPT_NOTE}"
    db.commit()
    return bool(applied)


def run_check(db: Session, business_id: int, engine: VerificationEngine, *,
              trigger: str = CheckTrigger.AUTO, job_id: Optional[int] = None) -> WebsiteCheck:
    """Full check for one business. Engine failures are stored in error_message."""
    check = start_check(db, business_id, trigger=trigger, job_id=job_id)
    business = db.get(Business, business_id)
    facts = facts_from_business(db, business)
    db.commit()  # end the read transaction before network work

    try:
        outcome = engine.run(facts)
    except Exception as exc:  # noqa: BLE001  one broken business must not stop a batch
        logger.exception("Website check %s failed", check.id)
        check.error_message = f"{type(exc).__name__}: {str(exc)[:500]}"
        check.finished_at = _now()
        db.commit()
        return check

    save_outcome(db, check, outcome)
    db.refresh(check)
    return check



def set_manual_decision(db: Session, business_id: int, *, status: str,
                        url: Optional[str] = None, note: Optional[str] = None) -> WebsiteCheck:
    """Store a person's decision as a MANUAL check and update the business summary.

    MANUAL_CONFIRMED_NO_WEBSITE is then kept by every automatic check. WEBSITE_FOUND
    needs the URL (validated by the API schema); later automatic re-checks verify it.
    """
    business = db.get(Business, business_id)
    if business is None or business.is_deleted or business.merged_into_id is not None:
        raise VerificationError(f"Бізнес {business_id} не знайдено або злитий з іншим")
    if status not in MANUAL_DECISIONS:
        raise VerificationError(f"Ручне рішення не може мати статус {status}")
    if status == WebsiteStatus.WEBSITE_FOUND and not url:
        raise VerificationError("Для рішення «є сайт» потрібна адреса сайту")
    if status != WebsiteStatus.WEBSITE_FOUND:
        url = None

    now = _now()
    reason = ("Вручну: власного сайту немає" if url is None else f"Вручну: власний сайт {url}")
    if note:
        reason = f"{reason}. Нотатка: {note}"
    check = WebsiteCheck(
        business_id=business.id, triggered_by=CheckTrigger.MANUAL, started_at=now,
        finished_at=now, status=status, confidence=1.0, reason=reason, selected_url=url,
        found_urls=[url] if url else [], checked_domains=[],
    )
    check.evidence.append(WebsiteCheckEvidence(
        step=CheckStep.MANUAL, source=MANUAL_SOURCE, url=url,
        classification=EvidenceClassification.OWN_SITE if url else None, snippet=note,
    ))
    db.add(check)
    business.website_status = status
    business.website_confidence = 1.0
    business.website_checked_at = now
    db.commit()
    db.refresh(check)
    return check
