"""Store found contacts on a business: insert-only, idempotent, one primary per type.

Rules:
- identity is (business_id, type, value_normalized), backed by the unique index
  ix_contacts_business_id_type_value: a value already stored is never added again;
- existing rows are never updated or deleted: the first source, URL, raw value,
  obtained_at and any manual verification_status / verified_at are kept;
- a contact deleted by a person (deleted_at set, stage 7) still counts as stored, so
  collection never brings it back; deleted contacts are never primary;
- each contact type has exactly one primary contact. An existing primary stays
  primary. Otherwise the best one is chosen: source rank (manual, osm, other
  sources, website), then the earliest stored (collectors store the most reliable
  value first). The business's main contact is the primary of the first type in
  ContactType.MAIN_ORDER (phone, e-mail, Instagram, ...).
Functions here flush but never commit: callers own the transaction.
"""
from dataclasses import dataclass, field
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.business import Contact, ContactSource, ContactType
from app.models.mixins import utcnow
from app.services.contacts.base import FoundContact


@dataclass
class StoreStats:
    added: int = 0
    known: int = 0
    invalid: int = 0
    added_by_type: dict[str, int] = field(default_factory=dict)
    added_by_source: dict[str, int] = field(default_factory=dict)


def source_rank(source: Optional[str]) -> int:
    return ContactSource.RANK.get(source or "", ContactSource.DEFAULT_RANK)


def _valid(contact: FoundContact) -> bool:
    return (contact.type in ContactType.ALL and bool(contact.normalized)
            and len(contact.normalized) <= 500 and bool(contact.source))


def add_contacts(db: Session, business_id: int, found: Iterable[FoundContact]) -> StoreStats:
    """Insert contacts the business does not have yet, then make sure primaries are set."""
    stats = StoreStats()
    present = {
        (row.type, row.value_normalized)
        for row in db.execute(
            select(Contact.type, Contact.value_normalized).where(Contact.business_id == business_id)
        )
    }
    for contact in found:
        if not _valid(contact):
            stats.invalid += 1
            continue
        if contact.identity in present:
            stats.known += 1
            continue
        present.add(contact.identity)
        db.add(Contact(
            business_id=business_id,
            type=contact.type,
            value_raw=(contact.raw or contact.normalized)[:500],
            value_normalized=contact.normalized,
            source=contact.source[:30],
            source_url=contact.source_url[:500] if contact.source_url else None,
            obtained_at=contact.obtained_at or utcnow(),
            is_primary=False,
        ))
        stats.added += 1
        stats.added_by_type[contact.type] = stats.added_by_type.get(contact.type, 0) + 1
        stats.added_by_source[contact.source] = stats.added_by_source.get(contact.source, 0) + 1
    db.flush()
    ensure_primary(db, business_id)
    return stats


def ensure_primary(db: Session, business_id: int) -> int:
    """Exactly one primary contact per type. Returns the number of rows changed."""
    rows = db.scalars(
        select(Contact).where(Contact.business_id == business_id, Contact.deleted_at.is_(None))
        .order_by(Contact.id)
    ).all()
    by_type: dict[str, list[Contact]] = {}
    for row in rows:
        by_type.setdefault(row.type, []).append(row)
    changed = 0
    for items in by_type.values():
        primaries = [row for row in items if row.is_primary]
        if len(primaries) == 1:
            continue
        pool = primaries or items  # several primaries after a merge: keep the best of them
        best = min(pool, key=lambda row: (source_rank(row.source), row.id))
        for row in items:
            should = row is best
            if bool(row.is_primary) != should:
                row.is_primary = should
                changed += 1
    if changed:
        db.flush()
    return changed


def main_contact(db: Session, business_id: int) -> Optional[Contact]:
    """The business's main contact: primary phone, else primary e-mail, Instagram, ..."""
    primaries = {
        row.type: row
        for row in db.scalars(
            select(Contact).where(Contact.business_id == business_id, Contact.is_primary.is_(True),
                                  Contact.deleted_at.is_(None))
            .order_by(Contact.id)
        )
    }
    for kind in ContactType.MAIN_ORDER:
        if kind in primaries:
            return primaries[kind]
    return None
