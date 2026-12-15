"""«Цей телефон також є в інших лідах» (stage 12.4).

The phones of a lead are compared by contacts.value_normalized (the index on
(type, value_normalized) of stage 1) with the live phone contacts of the other live
leads. Nothing is merged and no contact is changed here by itself:
- the answer only lists the other leads (name, city, CRM status) and their duplicate pair
  of Lead Finder (if any);
- «Об'єднати» goes through the existing duplicates mechanism — the pair is created as a
  candidate (or reopened) and resolve_merge() merges it, keeping the record the person
  chose — only after an explicit request;
- «Це різні бізнеси» rejects the pair (the phones stay where they are).
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, ValidationAppError
from app.models import Business, Category, Contact, DuplicateCandidate
from app.models.business import ContactType, DuplicateStatus
from app.models.crm import CrmStatus
from app.schemas.workflow import (
    PhoneDifferentOut,
    PhoneMatch,
    PhoneMatchesOut,
    PhoneMatchLead,
    PhoneMergeOut,
)
from app.services.crm.common import get_lead, live_conditions
from app.services.deduplication import service as dedup
from app.services.deduplication.matcher import compare
from app.workers.timeutil import as_utc

MAX_MATCHES = 20


def _phones(db: Session, business_id: int) -> list[str]:
    rows = db.scalars(select(Contact.value_normalized).where(
        Contact.business_id == business_id, Contact.type == ContactType.PHONE,
        Contact.deleted_at.is_(None)).order_by(Contact.is_primary.desc(), Contact.id))
    return list(dict.fromkeys(value for value in rows if value))


def _shared(db: Session, business_id: int, phones: list[str]) -> dict[int, list[str]]:
    """{other live lead: the shared phones}, the oldest leads first."""
    if not phones:
        return {}
    found: dict[int, list[str]] = {}
    rows = db.execute(
        select(Contact.business_id, Contact.value_normalized)
        .join(Business, Business.id == Contact.business_id)
        .where(Contact.type == ContactType.PHONE, Contact.deleted_at.is_(None),
               Contact.value_normalized.in_(phones), Contact.business_id != business_id,
               *live_conditions())
        .order_by(Contact.business_id, Contact.id))
    for other_id, value in rows:
        values = found.setdefault(other_id, [])
        if value not in values:
            values.append(value)
    return found


def _candidates(db: Session, business_id: int, ids: list[int]) -> dict[int, DuplicateCandidate]:
    if not ids:
        return {}
    rows = db.scalars(select(DuplicateCandidate).where(
        ((DuplicateCandidate.business_a_id == business_id)
         & DuplicateCandidate.business_b_id.in_(ids))
        | ((DuplicateCandidate.business_b_id == business_id)
           & DuplicateCandidate.business_a_id.in_(ids))))
    return {(row.business_b_id if row.business_a_id == business_id else row.business_a_id): row
            for row in rows}


def phone_matches(db: Session, business_id: int) -> PhoneMatchesOut:
    business = get_lead(db, business_id)
    phones = _phones(db, business.id)
    shared = _shared(db, business.id, phones)
    ids = list(shared)[:MAX_MATCHES]
    businesses = {b.id: b for b in db.scalars(select(Business).where(Business.id.in_(ids)))} \
        if ids else {}
    category_ids = {b.category_id for b in businesses.values() if b.category_id}
    names = dict(db.execute(select(Category.id, Category.name_uk)
                            .where(Category.id.in_(category_ids))).all()) if category_ids else {}
    pairs = _candidates(db, business.id, ids)
    matches = []
    for other_id in ids:
        other = businesses[other_id]
        pair = pairs.get(other_id)
        matches.append(PhoneMatch(
            lead=PhoneMatchLead(
                id=other.id, name=other.name, city_name=other.city_name, address=other.address,
                category_name=names.get(other.category_id), crm_status=other.crm_status,
                crm_status_label=CrmStatus.LABELS.get(other.crm_status, other.crm_status),
                website_status=other.website_status, created_at=as_utc(other.created_at)),
            phones=shared[other_id],
            candidate_id=pair.id if pair is not None else None,
            candidate_status=pair.status if pair is not None else None))
    return PhoneMatchesOut(business_id=business.id, phones=phones, matches=matches,
                           total=len(shared), truncated=len(shared) > len(ids))


def _pair(db: Session, business_id: int, other_id: int) -> DuplicateCandidate:
    """The duplicate pair of two leads that share a phone (created as PENDING if absent)."""
    if business_id == other_id:
        raise ValidationAppError("Це той самий лід")
    business = get_lead(db, business_id)
    other = get_lead(db, other_id)
    if other_id not in _shared(db, business.id, _phones(db, business.id)):
        raise ConflictError("У цих лідів більше немає спільного телефону: онови картку",
                            code="no_shared_phone")
    pair = _candidates(db, business.id, [other.id]).get(other.id)
    if pair is not None:
        return pair
    result = compare(dedup.snapshot(db, business), dedup.snapshot(db, other),
                     max_distance_m=100.0)
    reasons = result.reasons or [{"code": "phone", "text": "Спільний телефон"}]
    low, high = dedup._pair(business.id, other.id)
    pair = DuplicateCandidate(business_a_id=low, business_b_id=high, score=result.score,
                              reasons=reasons, status=DuplicateStatus.PENDING)
    db.add(pair)
    db.flush()
    return pair


def merge(db: Session, business_id: int, other_id: int, keep_id: int) -> PhoneMergeOut:
    """Merge two leads with a shared phone — only on the person's request."""
    if keep_id not in (business_id, other_id):
        raise ValidationAppError("Залишити можна лише один із цих двох лідів")
    pair = _pair(db, business_id, other_id)
    if pair.status == DuplicateStatus.MERGED:
        db.rollback()
        raise ConflictError("Цю пару вже об'єднано", code="already_merged")
    if pair.status == DuplicateStatus.REJECTED:
        # The person marked them as different before and now asks to merge: their latest
        # explicit decision wins.
        pair.status = DuplicateStatus.PENDING
        pair.resolved_at = None
    db.commit()
    kept = dedup.resolve_merge(db, pair.id, keep_id)
    dropped = other_id if kept.id == business_id else business_id
    return PhoneMergeOut(kept_business_id=kept.id, merged_business_id=dropped,
                         candidate_id=pair.id)


def mark_different(db: Session, business_id: int, other_id: int) -> PhoneDifferentOut:
    pair = _pair(db, business_id, other_id)
    if pair.status == DuplicateStatus.REJECTED:
        db.commit()
        return PhoneDifferentOut(candidate_id=pair.id, candidate_status=pair.status)
    if pair.status == DuplicateStatus.MERGED:
        db.rollback()
        raise ConflictError("Цю пару вже об'єднано", code="already_merged")
    db.commit()
    rejected = dedup.resolve_reject(db, pair.id)
    return PhoneDifferentOut(candidate_id=rejected.id, candidate_status=rejected.status)
