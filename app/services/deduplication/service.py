"""Duplicate detection against the database, automatic and manual merging."""
import logging
import math
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models import Business, BusinessSource, Contact, DuplicateCandidate
from app.models.business import ContactType, DuplicateStatus
from app.models.mixins import utcnow
from app.services.contacts.store import ensure_primary
from app.services.crm.merge import merge_crm
from app.services.deduplication.matcher import MatchResult, Snapshot, compare

logger = logging.getLogger(__name__)

MAX_NEIGHBOURS = 200
_COPY_IF_EMPTY = ("address", "lat", "lon", "website_url", "category_id", "geo_place_id",
                  "region_name", "city_name")


@dataclass
class DedupOutcome:
    merged_into: Optional[int] = None
    candidates: int = 0


def _phones(db: Session, business_id: int) -> frozenset:
    rows = db.scalars(
        select(Contact.value_normalized).where(
            Contact.business_id == business_id, Contact.type == ContactType.PHONE,
            Contact.deleted_at.is_(None),
        )
    )
    return frozenset(rows)


def snapshot(db: Session, business: Business) -> Snapshot:
    return Snapshot(
        id=business.id,
        name=business.name,
        lat=business.lat,
        lon=business.lon,
        address=business.address,
        phones=_phones(db, business.id),
    )


def resolve_live(db: Session, business: Business) -> Business:
    """Follow merged_into_id to the business that is still alive."""
    seen = set()
    current = business
    while current.merged_into_id is not None and current.id not in seen:
        seen.add(current.id)
        target = db.get(Business, current.merged_into_id)
        if target is None:
            break
        current = target
    return current


def _neighbours(db: Session, business: Business, phones: frozenset, max_distance_m: float):
    conditions = []
    if phones:
        phone_owners = select(Contact.business_id).where(
            Contact.type == ContactType.PHONE, Contact.value_normalized.in_(sorted(phones)),
            Contact.deleted_at.is_(None),
        )
        conditions.append(Business.id.in_(phone_owners))
    if business.lat is not None and business.lon is not None:
        d_lat = max_distance_m / 111_000
        d_lon = max_distance_m / (111_000 * max(0.2, math.cos(math.radians(business.lat))))
        conditions.append(
            Business.lat.between(business.lat - d_lat, business.lat + d_lat)
            & Business.lon.between(business.lon - d_lon, business.lon + d_lon)
        )
    if not conditions:
        return []
    statement = (
        select(Business)
        .where(Business.id != business.id, Business.is_deleted.is_(False), or_(*conditions))
        .order_by(Business.id)
        .limit(MAX_NEIGHBOURS)
    )
    return list(db.scalars(statement))


def _pair(a_id: int, b_id: int) -> tuple[int, int]:
    return (a_id, b_id) if a_id < b_id else (b_id, a_id)


def _upsert_candidate(db: Session, a_id: int, b_id: int, result: MatchResult) -> bool:
    low, high = _pair(a_id, b_id)
    existing = db.scalar(
        select(DuplicateCandidate).where(
            DuplicateCandidate.business_a_id == low, DuplicateCandidate.business_b_id == high
        )
    )
    if existing is not None:
        if existing.status == DuplicateStatus.PENDING:
            existing.score = result.score
            existing.reasons = result.reasons
        return False
    db.add(DuplicateCandidate(
        business_a_id=low, business_b_id=high, score=result.score,
        reasons=result.reasons, status=DuplicateStatus.PENDING,
    ))
    return True


def check_new_business(db: Session, business: Business, *, max_distance_m: float) -> DedupOutcome:
    """Compare a freshly stored business with its neighbours.

    High confidence -> merge into the older business. Otherwise -> candidates for review.
    """
    db.flush()
    new = snapshot(db, business)
    scored = []
    for other in _neighbours(db, business, new.phones, max_distance_m):
        result = compare(new, snapshot(db, other), max_distance_m=max_distance_m)
        if result.is_candidate:
            scored.append((result, other))
    if not scored:
        return DedupOutcome()

    scored.sort(key=lambda item: (-item[0].score, item[1].id))
    best_result, best = scored[0]
    if best_result.auto_merge:
        merge_businesses(db, keep=best, drop=business)
        return DedupOutcome(merged_into=best.id)

    created = sum(1 for result, other in scored if _upsert_candidate(db, business.id, other.id, result))
    return DedupOutcome(candidates=created)


def merge_businesses(db: Session, *, keep: Business, drop: Business) -> Business:
    """Move sources, contacts and CRM data (stage 7) from `drop` to `keep`. Nothing is deleted."""
    if keep.id == drop.id:
        raise ConflictError("Не можна об'єднати бізнес сам із собою")
    if keep.is_deleted or drop.is_deleted:
        raise ConflictError("Один із бізнесів уже об'єднано з іншим")

    for name in _COPY_IF_EMPTY:
        if getattr(keep, name) is None and getattr(drop, name) is not None:
            setattr(keep, name, getattr(drop, name))

    db.flush()
    for source in db.scalars(select(BusinessSource).where(BusinessSource.business_id == drop.id)):
        source.business_id = keep.id

    present = {
        (contact.type, contact.value_normalized)
        for contact in db.scalars(select(Contact).where(Contact.business_id == keep.id))
    }
    for contact in db.scalars(select(Contact).where(Contact.business_id == drop.id)):
        identity = (contact.type, contact.value_normalized)
        if identity in present:
            db.delete(contact)
        else:
            present.add(identity)
            contact.business_id = keep.id

    now = utcnow()
    low, high = _pair(keep.id, drop.id)
    for candidate in db.scalars(
        select(DuplicateCandidate).where(
            or_(
                DuplicateCandidate.business_a_id == drop.id,
                DuplicateCandidate.business_b_id == drop.id,
            )
        )
    ):
        if (candidate.business_a_id, candidate.business_b_id) == (low, high):
            candidate.status = DuplicateStatus.MERGED
            candidate.resolved_at = now
        elif candidate.status == DuplicateStatus.PENDING:
            db.delete(candidate)

    merge_crm(db, keep=keep, drop=drop)  # interactions, reminders, history, status, priority
    drop.is_deleted = True
    drop.merged_into_id = keep.id
    db.flush()
    ensure_primary(db, keep.id)  # both sides may have had a primary of the same type
    logger.info("Business %s merged into %s", drop.id, keep.id)
    return keep


def get_candidate(db: Session, candidate_id: int) -> DuplicateCandidate:
    candidate = db.get(DuplicateCandidate, candidate_id)
    if candidate is None:
        raise NotFoundError("Пару дублікатів не знайдено")
    return candidate


def resolve_merge(db: Session, candidate_id: int, keep_id: Optional[int]) -> Business:
    candidate = get_candidate(db, candidate_id)
    if candidate.status != DuplicateStatus.PENDING:
        raise ConflictError("Цю пару вже розглянуто")
    ids = (candidate.business_a_id, candidate.business_b_id)
    keep_id = keep_id or ids[0]
    if keep_id not in ids:
        raise ConflictError("keep_id має бути одним із бізнесів пари")
    drop_id = ids[1] if keep_id == ids[0] else ids[0]
    keep = merge_businesses(db, keep=db.get(Business, keep_id), drop=db.get(Business, drop_id))
    db.commit()
    return keep


def resolve_reject(db: Session, candidate_id: int) -> DuplicateCandidate:
    candidate = get_candidate(db, candidate_id)
    if candidate.status != DuplicateStatus.PENDING:
        raise ConflictError("Цю пару вже розглянуто")
    candidate.status = DuplicateStatus.REJECTED
    candidate.resolved_at = utcnow()
    db.commit()
    return candidate

