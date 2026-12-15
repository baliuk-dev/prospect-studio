"""Collect public contacts for one business and store them.

Sources, in order:
 1. stored business sources (business_sources.raw, e.g. OSM tags): phones, e-mail,
    Instagram / Facebook / Telegram / TikTok and other channels the source publishes;
 2. the business's own website, only when verification confirmed it
    (businesses.website_status = WEBSITE_FOUND and the latest WEBSITE_FOUND check
    has selected_url). Unconfirmed, broken or foreign sites are not read: their
    contacts could belong to someone else.
Nothing is invented: a value is stored only if it was found as published.
Re-collection is safe: known values are skipped, nothing is overwritten or deleted.

Network work happens outside any write transaction (short SQLite transactions):
read facts and commit, fetch the site, then write all contacts in one transaction.
"""
import logging
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.business import Business, BusinessSource
from app.models.verification import WebsiteCheck, WebsiteStatus
from app.services.contacts.base import ContactMethod, FoundContact, unique
from app.services.contacts.collector import ContactCollector, PageVisit
from app.services.contacts.extract import contacts_from_osm_tags
from app.services.contacts.store import StoreStats, add_contacts
from app.services.deduplication.service import resolve_live

logger = logging.getLogger(__name__)


class ContactCollectionError(Exception):
    pass


@dataclass
class ContactCollectionResult:
    business_id: int
    site_url: Optional[str] = None
    site_skipped_reason: Optional[str] = None
    found: int = 0
    added: int = 0
    known: int = 0
    added_by_type: dict[str, int] = field(default_factory=dict)
    added_by_source: dict[str, int] = field(default_factory=dict)
    pages: list[PageVisit] = field(default_factory=list)
    requests_made: int = 0
    skipped_over_limit: int = 0
    errors: list[str] = field(default_factory=list)


def _live_business(db: Session, business_id: int) -> Business:
    business = db.get(Business, business_id)
    if business is None:
        raise ContactCollectionError(f"Бізнес {business_id} не знайдено")
    live = resolve_live(db, business)
    if live.is_deleted or live.merged_into_id is not None:
        raise ContactCollectionError(f"Бізнес {business_id} видалено або злито з іншим")
    return live


def contacts_from_sources(db: Session, business: Business) -> list[FoundContact]:
    """Contacts from every stored source of the business (OSM tags today)."""
    found: list[FoundContact] = []
    for source in db.scalars(
        select(BusinessSource).where(BusinessSource.business_id == business.id)
        .order_by(BusinessSource.id)
    ):
        raw = source.raw if isinstance(source.raw, dict) else {}
        tags = raw.get("tags")
        if not isinstance(tags, dict):
            continue
        for value in contacts_from_osm_tags(tags):
            found.append(FoundContact(
                type=value.type, raw=value.raw, normalized=value.normalized,
                source=source.source, source_url=source.source_url,
                obtained_at=source.fetched_at, method=ContactMethod.TAG,
            ))
    return unique(found)


def website_for_contacts(db: Session, business: Business) -> tuple[Optional[str], Optional[str]]:
    """(confirmed own website URL, None) or (None, reason why the website is not read)."""
    if business.website_status != WebsiteStatus.WEBSITE_FOUND:
        status = business.website_status or "не перевірено"
        return None, f"Власний сайт не підтверджено (статус: {status})"
    check = db.scalar(
        select(WebsiteCheck)
        .where(WebsiteCheck.business_id == business.id,
               WebsiteCheck.status == WebsiteStatus.WEBSITE_FOUND,
               WebsiteCheck.selected_url.is_not(None))
        .order_by(WebsiteCheck.id.desc())
        .limit(1)
    )
    if check is None:
        return None, "Немає перевірки з підтвердженим сайтом"
    return check.selected_url, None


def _write(db: Session, business_id: int, found: list[FoundContact]) -> tuple[int, StoreStats]:
    """Store in one transaction. A concurrent insert of the same value is retried once."""
    for attempt in (1, 2):
        try:
            target = _live_business(db, business_id)  # merged while we were fetching?
            stats = add_contacts(db, target.id, found)
            db.commit()
            return target.id, stats
        except IntegrityError:
            db.rollback()
            if attempt == 2:
                raise
            logger.info("Contacts of business %s changed concurrently, retrying", business_id)
    raise AssertionError("unreachable")


def collect_contacts(
    db: Session,
    business_id: int,
    collector: Optional[ContactCollector] = None,
    *,
    use_sources: bool = True,
    use_website: bool = True,
) -> ContactCollectionResult:
    """Collect and store contacts. Without a collector the website step is skipped."""
    business = _live_business(db, business_id)
    result = ContactCollectionResult(business_id=business.id)
    found: list[FoundContact] = []
    if use_sources:
        found.extend(contacts_from_sources(db, business))

    site_url: Optional[str] = None
    if use_website and collector is not None:
        site_url, result.site_skipped_reason = website_for_contacts(db, business)
    elif use_website:
        result.site_skipped_reason = "Збір із сайту не запускався"
    db.commit()  # end the read transaction before network work

    if site_url and collector is not None:
        result.site_url = site_url
        try:
            site = collector.collect(site_url)
        except Exception as exc:  # noqa: BLE001  one broken site must not stop a batch
            logger.exception("Contact collection from %s failed", site_url)
            result.errors.append(f"{type(exc).__name__}: {str(exc)[:300]}")
        else:
            found.extend(site.contacts)
            result.pages = site.pages
            result.requests_made = site.requests_made
            result.skipped_over_limit = site.skipped_over_limit
            if site.error:
                result.errors.append(site.error)

    found = unique(found)
    result.found = len(found)
    result.business_id, stats = _write(db, business.id, found)
    result.added, result.known = stats.added, stats.known
    result.added_by_type = stats.added_by_type
    result.added_by_source = stats.added_by_source
    logger.info("Contacts for business %s: %d found, %d new, %d already known",
                result.business_id, result.found, result.added, result.known)
    return result

