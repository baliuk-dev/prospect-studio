"""Read-side helpers for the verification API (lists, detail, contacts, checks, jobs)."""
from typing import Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import NotFoundError
from app.models import Business, BusinessSource, Category, Contact, Job, WebsiteCheck
from app.models.business import ContactType
from app.models.verification import CheckTrigger, WebsiteStatus
from app.schemas.verification import (
    MAX_BATCH_BUSINESSES,
    UNCHECKED,
    UNDETERMINED,
    BusinessIdsResponse,
    ContactCollectionOut,
    ContactDetailOut,
    NextUndeterminedOut,
    PageVisitOut,
    VerificationBusinessDetail,
    VerificationBusinessList,
    VerificationBusinessOut,
    VerificationJobOut,
    WebsiteCheckDetail,
    WebsiteCheckListResponse,
    WebsiteCheckOut,
)
from app.services.contacts.service import ContactCollectionResult
from app.services.deduplication.normalize import normalize_name
from app.services.discovery.views import job_out
from app.workers.timeutil import as_utc

_MAIN_RANK = {kind: rank for rank, kind in enumerate(ContactType.MAIN_ORDER)}


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def business_conditions(status: Optional[str] = None, q: Optional[str] = None,
                        job_id: Optional[int] = None, city: Optional[str] = None,
                        category_id: Optional[int] = None) -> list:
    """Live businesses, optionally by website status, name, the discovery job that found
    them and (stage 12.4) city and category."""
    conditions = [Business.is_deleted.is_(False), Business.merged_into_id.is_(None)]
    if status == UNCHECKED:
        conditions.append(Business.website_status.is_(None))
    elif status == UNDETERMINED:
        conditions.append(or_(Business.website_status.is_(None),
                              Business.website_status == WebsiteStatus.UNCERTAIN))
    elif status:
        conditions.append(Business.website_status == status)
    if city:
        conditions.append(Business.city_name == city)
    if category_id is not None:
        conditions.append(Business.category_id == category_id)
    name = normalize_name(q or "")
    if name:
        conditions.append(
            Business.name_normalized.like(f"%{_escape_like(name)}%", escape="\\")
        )
    if job_id is not None:
        conditions.append(Business.id.in_(
            select(BusinessSource.business_id).where(BusinessSource.job_id == job_id)
        ))
    return conditions


def get_live_business(db: Session, business_id: int) -> Business:
    business = db.get(Business, business_id)
    if business is None or business.is_deleted:
        raise NotFoundError("Бізнес не знайдено")
    if business.merged_into_id is not None:
        raise NotFoundError(
            f"Бізнес об'єднано з #{business.merged_into_id}: відкрий той запис",
            details={"merged_into_id": business.merged_into_id},
        )
    return business


def contact_out(contact: Contact) -> ContactDetailOut:
    return ContactDetailOut(
        id=contact.id, type=contact.type, value=contact.value_normalized,
        value_raw=contact.value_raw, source=contact.source, source_url=contact.source_url,
        obtained_at=as_utc(contact.obtained_at), verification_status=contact.verification_status,
        is_primary=contact.is_primary,
    )


def business_contacts(db: Session, business_id: int) -> list[ContactDetailOut]:
    """Primary first, then in ContactType.MAIN_ORDER, then in the order they were stored."""
    rows = db.scalars(select(Contact).where(Contact.business_id == business_id,
                                            Contact.deleted_at.is_(None))
                      .order_by(Contact.id)).all()
    rows = sorted(rows, key=lambda c: (_MAIN_RANK.get(c.type, 99), not c.is_primary, c.id))
    return [contact_out(row) for row in rows]


def _latest_checks(db: Session, ids: list[int]) -> dict[int, WebsiteCheck]:
    latest = (select(func.max(WebsiteCheck.id))
              .where(WebsiteCheck.business_id.in_(ids), WebsiteCheck.finished_at.is_not(None))
              .group_by(WebsiteCheck.business_id))
    return {c.business_id: c for c in db.scalars(select(WebsiteCheck).where(
        WebsiteCheck.id.in_(latest)))}


def _found_urls(db: Session, ids: list[int]) -> dict[int, str]:
    """The website contact collection would read: latest WEBSITE_FOUND check's selected_url."""
    latest = (select(func.max(WebsiteCheck.id))
              .where(WebsiteCheck.business_id.in_(ids),
                     WebsiteCheck.status == WebsiteStatus.WEBSITE_FOUND,
                     WebsiteCheck.selected_url.is_not(None))
              .group_by(WebsiteCheck.business_id))
    return dict(db.execute(select(WebsiteCheck.business_id, WebsiteCheck.selected_url)
                           .where(WebsiteCheck.id.in_(latest))).all())


def _kept_manual(check: Optional[WebsiteCheck], status_is_manual: bool) -> bool:
    """An automatic check finished while the status is manual: its result was not applied.

    A manual decision made after a check is itself a newer (MANUAL) check, so when the
    latest check is automatic and the status is manual, the status was kept.
    """
    return (check is not None and status_is_manual and check.status is not None
            and check.triggered_by != CheckTrigger.MANUAL)


def business_rows(db: Session, businesses: list[Business]) -> list[VerificationBusinessOut]:
    """Current website status + latest check of each business (used by the CRM card too)."""
    return _rows(db, businesses)


def _rows(db: Session, businesses: list[Business]) -> list[VerificationBusinessOut]:
    ids = [b.id for b in businesses]
    if not ids:
        return []
    checks = _latest_checks(db, ids)
    urls = _found_urls(db, ids)
    counts = dict(db.execute(select(Contact.business_id, func.count(Contact.id))
                             .where(Contact.business_id.in_(ids),
                                    Contact.deleted_at.is_(None))
                             .group_by(Contact.business_id)).all())
    main: dict[int, Contact] = {}
    for contact in db.scalars(select(Contact).where(Contact.business_id.in_(ids),
                                                   Contact.is_primary.is_(True),
                                                   Contact.deleted_at.is_(None))
                              .order_by(Contact.id)):
        current = main.get(contact.business_id)
        if current is None or _MAIN_RANK.get(contact.type, 99) < _MAIN_RANK.get(current.type, 99):
            main[contact.business_id] = contact
    category_ids = {b.category_id for b in businesses if b.category_id}
    names = dict(db.execute(select(Category.id, Category.name_uk)
                            .where(Category.id.in_(category_ids))).all()) if category_ids else {}

    items = []
    for b in businesses:
        check = checks.get(b.id)
        manual = b.website_status in WebsiteStatus.MANUAL
        items.append(VerificationBusinessOut(
            # Current status: always the business summary, never the latest check.
            id=b.id, name=b.name, website_url=b.website_url, website_status=b.website_status,
            website_confidence=b.website_confidence,
            website_checked_at=as_utc(b.website_checked_at),
            status_is_manual=manual,
            category_name=names.get(b.category_id), city_name=b.city_name, address=b.address,
            selected_url=urls.get(b.id) if b.website_status == WebsiteStatus.WEBSITE_FOUND
            else None,
            # Latest check result: history, reported next to the status.
            last_check_id=check.id if check else None,
            last_check_status=check.status if check else None,
            last_check_confidence=check.confidence if check else None,
            last_check_at=as_utc(check.finished_at) if check else None,
            last_check_error=check.error_message if check else None,
            last_check_kept_manual=_kept_manual(check, manual),
            last_reason=check.reason if check else None,
            last_triggered_by=check.triggered_by if check else None,
            contacts_count=counts.get(b.id, 0),
            main_contact=contact_out(main[b.id]) if b.id in main else None,
        ))
    return items


def list_businesses(db: Session, *, status: Optional[str], q: Optional[str],
                    job_id: Optional[int], limit: int, offset: int, city: Optional[str] = None,
                    category_id: Optional[int] = None) -> VerificationBusinessList:
    conditions = business_conditions(status, q, job_id, city, category_id)
    total = db.scalar(select(func.count(Business.id)).where(*conditions)) or 0
    rows = list(db.scalars(select(Business).where(*conditions)
                           .order_by(Business.name_normalized, Business.id)
                           .limit(limit).offset(offset)))
    return VerificationBusinessList(items=_rows(db, rows), total=total, limit=limit,
                                    offset=offset)


def business_ids(db: Session, *, status: Optional[str], q: Optional[str],
                 job_id: Optional[int], city: Optional[str] = None,
                 category_id: Optional[int] = None) -> BusinessIdsResponse:
    conditions = business_conditions(status, q, job_id, city, category_id)
    total = db.scalar(select(func.count(Business.id)).where(*conditions)) or 0
    ids = list(db.scalars(select(Business.id).where(*conditions)
                          .order_by(Business.name_normalized, Business.id)
                          .limit(MAX_BATCH_BUSINESSES)))
    return BusinessIdsResponse(ids=ids, total=total, truncated=total > len(ids))


def _after(business: Business):
    """Businesses after this one in the list order (name_normalized, id)."""
    return or_(Business.name_normalized > business.name_normalized,
               and_(Business.name_normalized == business.name_normalized,
                    Business.id > business.id))


def next_undetermined(db: Session, *, after_id: Optional[int], status: Optional[str],
                      q: Optional[str], job_id: Optional[int], city: Optional[str],
                      category_id: Optional[int]) -> NextUndeterminedOut:
    """Stage 12.4 (Quick Review): the next business without a decision after `after_id`.

    "Without a decision" = not checked or «Невизначено» (the list's status filter narrows it
    when it is one of them). Read only: nothing is checked or decided here."""
    wanted = status if status in (UNCHECKED, WebsiteStatus.UNCERTAIN) else UNDETERMINED
    base = business_conditions(wanted, q, job_id, city, category_id)
    remaining = db.scalar(select(func.count(Business.id)).where(*base)) or 0
    ordered = select(Business).order_by(Business.name_normalized, Business.id).limit(1)
    current = db.get(Business, after_id) if after_id else None
    found, wrapped = None, False
    if current is not None:
        found = db.scalar(ordered.where(*base, _after(current)))
        if found is None:
            found = db.scalar(ordered.where(*base, Business.id != current.id))
            wrapped = found is not None
    else:
        found = db.scalar(ordered.where(*base))
    if found is None:
        return NextUndeterminedOut(id=None, remaining=remaining)
    listed = business_conditions(status, q, job_id, city, category_id)
    position = None
    if db.scalar(select(Business.id).where(*listed, Business.id == found.id)) is not None:
        position = db.scalar(select(func.count(Business.id)).where(
            *listed, or_(Business.name_normalized < found.name_normalized,
                         and_(Business.name_normalized == found.name_normalized,
                              Business.id < found.id)))) or 0
    return NextUndeterminedOut(id=found.id, remaining=remaining, position=position,
                               wrapped=wrapped)


def business_detail(db: Session, business_id: int) -> VerificationBusinessDetail:
    business = get_live_business(db, business_id)
    row = _rows(db, [business])[0]
    sources = db.scalars(select(BusinessSource.source_url)
                         .where(BusinessSource.business_id == business.id,
                                BusinessSource.source_url.is_not(None))
                         .order_by(BusinessSource.id)).all()
    return VerificationBusinessDetail(
        **row.model_dump(),
        source_urls=list(sources),
        contacts=business_contacts(db, business.id),
    )


def business_checks(db: Session, business_id: int, *, limit: int,
                    offset: int) -> WebsiteCheckListResponse:
    business = get_live_business(db, business_id)
    condition = WebsiteCheck.business_id == business.id
    total = db.scalar(select(func.count(WebsiteCheck.id)).where(condition)) or 0
    rows = db.scalars(select(WebsiteCheck).where(condition).order_by(WebsiteCheck.id.desc())
                      .limit(limit).offset(offset))
    return WebsiteCheckListResponse(items=[check_out(c) for c in rows], total=total)


def check_out(check: WebsiteCheck) -> WebsiteCheckOut:
    out = WebsiteCheckOut.model_validate(check)
    out.started_at, out.finished_at = as_utc(check.started_at), as_utc(check.finished_at)
    return out


def check_detail(db: Session, check_id: int) -> WebsiteCheckDetail:
    check = db.scalar(select(WebsiteCheck).options(selectinload(WebsiteCheck.evidence))
                      .where(WebsiteCheck.id == check_id))
    if check is None:
        raise NotFoundError("Перевірку не знайдено")
    detail = WebsiteCheckDetail.model_validate(check)
    detail.started_at, detail.finished_at = as_utc(check.started_at), as_utc(check.finished_at)
    for item in detail.evidence:
        item.created_at = as_utc(item.created_at)
    return detail


def collection_out(db: Session, result: ContactCollectionResult) -> ContactCollectionOut:
    return ContactCollectionOut(
        business_id=result.business_id, site_url=result.site_url,
        site_skipped_reason=result.site_skipped_reason, found=result.found,
        added=result.added, known=result.known, added_by_type=result.added_by_type,
        added_by_source=result.added_by_source,
        pages=[PageVisitOut.model_validate(page) for page in result.pages],
        requests_made=result.requests_made, skipped_over_limit=result.skipped_over_limit,
        errors=result.errors, contacts=business_contacts(db, result.business_id),
    )


def verification_job_out(job: Job) -> VerificationJobOut:
    stats = (job.cursor or {}).get("stats") if isinstance(job.cursor, dict) else None
    clean = {str(k): int(v) for k, v in (stats or {}).items() if isinstance(v, int)}
    return VerificationJobOut(**job_out(job).model_dump(), stats=clean)
