"""Manual contact management on top of the existing contacts table.

Rules (see also app/services/contacts/store.py):
- one table, one identity (business_id, type, value_normalized), the same normalisers
  as contact collection (E.164 phones, lower-case e-mails, canonical profile URLs);
- a value added by hand is stored with source="manual". A value that already exists
  is not added again and is never overwritten (409);
- only contacts added by a person can change their value; an automatically collected
  contact can be marked primary / verified or deleted, but its value stays as found;
- deleting is a soft delete (deleted_at): collection will not bring the value back.
  Adding the same value by hand later restores the row;
- one primary contact per type; the business's main contact is the primary of the
  first type in ContactType.MAIN_ORDER (phone, e-mail, Instagram, ...).
"""
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models import Contact
from app.models.business import ContactSource, ContactType, ContactVerification
from app.models.crm import ActivityEntity
from app.models.mixins import utcnow
from app.schemas.crm import ContactCreate, ContactOut, ContactUpdate
from app.schemas.verification import clean_http_url
from app.services.contacts.emails import is_public_email, normalize_email
from app.services.contacts.phones import is_plausible_phone, normalize_phone
from app.services.contacts.social import PLATFORMS, normalize_other, normalize_social
from app.services.contacts.store import ensure_primary
from app.services.crm import activity
from app.services.crm.common import get_lead, touch
from app.workers.timeutil import as_utc

MAIN_RANK = {kind: rank for rank, kind in enumerate(ContactType.MAIN_ORDER)}
LIVE = Contact.deleted_at.is_(None)


def normalize_contact(kind: str, value: str) -> str:
    """The stored (normalized) value or ValidationAppError with a clear message."""
    text = (value or "").strip()
    normalized: Optional[str] = None
    if kind == ContactType.PHONE:
        normalized = normalize_phone(text)
        if not is_plausible_phone(normalized):
            raise ValidationAppError(
                "Некоректний номер телефону. Приклад: +380 67 123 45 67 або 067 123 45 67"
            )
    elif kind == ContactType.EMAIL:
        normalized = normalize_email(text)
        if not is_public_email(normalized):
            raise ValidationAppError("Некоректна адреса email")
    elif kind in PLATFORMS:
        normalized = normalize_social(kind, text, allow_handle=True)
        if not normalized:
            label = activity.CONTACT_LABELS.get(kind, kind)
            raise ValidationAppError(
                f"Некоректне посилання на профіль {label}. Вкажи адресу профілю або @ім'я"
            )
    elif kind == ContactType.OTHER:
        normalized = normalize_other(text)
        if not normalized:
            try:
                normalized = clean_http_url(text)
            except ValueError as exc:
                raise ValidationAppError(
                    "Для типу «Інше» вкажи посилання (https://…) на профіль або сторінку"
                ) from exc
    else:
        raise ValidationAppError("Невідомий тип контакту")
    if not normalized or len(normalized) > 500:
        raise ValidationAppError("Контакт задовгий (максимум 500 символів)")
    return normalized


def is_verified(contact: Contact) -> bool:
    return contact.verification_status == ContactVerification.VERIFIED


def contact_out(contact: Contact) -> ContactOut:
    return ContactOut(
        id=contact.id, type=contact.type, value=contact.value_normalized,
        value_raw=contact.value_raw, source=contact.source, source_url=contact.source_url,
        obtained_at=as_utc(contact.obtained_at), is_primary=bool(contact.is_primary),
        verified=is_verified(contact), verified_at=as_utc(contact.verified_at),
        editable=contact.source == ContactSource.MANUAL,
    )


def sort_key(contact: Contact):
    return MAIN_RANK.get(contact.type, 99), not contact.is_primary, contact.id


def list_contacts(db: Session, business_id: int) -> list[ContactOut]:
    rows = db.scalars(select(Contact).where(Contact.business_id == business_id, LIVE)).all()
    return [contact_out(row) for row in sorted(rows, key=sort_key)]


def pick_main(contacts) -> Optional[Contact]:
    """The main contact among one business's live contacts: the primary contact of the
    first type in MAIN_ORDER (lowest id on a tie). None without a primary contact."""
    main: Optional[Contact] = None
    for contact in sorted(contacts, key=lambda row: row.id):
        if not contact.is_primary or contact.deleted_at is not None:
            continue
        if main is None or MAIN_RANK.get(contact.type, 99) < MAIN_RANK.get(main.type, 99):
            main = contact
    return main


def main_contacts(db: Session, ids: list[int]) -> dict[int, Contact]:
    """business_id -> main contact (primary of the first type in MAIN_ORDER)."""
    if not ids:
        return {}
    grouped: dict[int, list[Contact]] = {}
    for contact in db.scalars(select(Contact).where(
            Contact.business_id.in_(ids), Contact.is_primary.is_(True), LIVE)):
        grouped.setdefault(contact.business_id, []).append(contact)
    main = {business_id: pick_main(rows) for business_id, rows in grouped.items()}
    return {business_id: contact for business_id, contact in main.items() if contact}


def contact_counts(db: Session, ids: list[int]) -> dict[int, int]:
    if not ids:
        return {}
    return dict(db.execute(
        select(Contact.business_id, func.count(Contact.id))
        .where(Contact.business_id.in_(ids), LIVE).group_by(Contact.business_id)
    ).all())


def _get_live_contact(db: Session, contact_id: int) -> Contact:
    contact = db.get(Contact, contact_id)
    if contact is None or contact.deleted_at is not None:
        raise NotFoundError("Контакт не знайдено")
    get_lead(db, contact.business_id)  # merged or deleted business -> 404
    return contact


def _set_primary(db: Session, contact: Contact) -> bool:
    if contact.is_primary:
        return False
    for other in db.scalars(select(Contact).where(
            Contact.business_id == contact.business_id, Contact.type == contact.type,
            Contact.id != contact.id, Contact.is_primary.is_(True))):
        other.is_primary = False
    contact.is_primary = True
    return True


def _set_verified(contact: Contact, verified: bool) -> bool:
    if is_verified(contact) == verified:
        return False
    contact.verification_status = ContactVerification.VERIFIED if verified else None
    contact.verified_at = utcnow() if verified else None
    return True


def add_contact(db: Session, business_id: int, data: ContactCreate) -> ContactOut:
    get_lead(db, business_id)
    normalized = normalize_contact(data.type, data.value)
    existing = db.scalar(select(Contact).where(
        Contact.business_id == business_id, Contact.type == data.type,
        Contact.value_normalized == normalized))
    if existing is not None and existing.deleted_at is None:
        raise ConflictError("Такий контакт у цього бізнесу вже є",
                            details={"contact_id": existing.id})
    if existing is not None:  # deleted earlier: bring the stored row back as it was
        contact = existing
        contact.deleted_at = None
        contact.is_primary = False
        action = "restored"
    else:
        contact = Contact(
            business_id=business_id, type=data.type, value_raw=data.value[:500],
            value_normalized=normalized, source=ContactSource.MANUAL,
            source_url=data.source_url, obtained_at=utcnow(), is_primary=False,
        )
        db.add(contact)
        action = "added"
    try:
        db.flush()
    except IntegrityError as exc:  # the same value was added at the same moment
        db.rollback()
        raise ConflictError("Такий контакт у цього бізнесу вже є") from exc
    if data.verified:
        _set_verified(contact, True)
    if data.is_primary:
        _set_primary(db, contact)
    db.flush()
    ensure_primary(db, business_id)
    activity.log(db, business_id, ActivityEntity.CONTACT, action, entity_id=contact.id,
                 field=contact.type, new=contact.value_normalized)
    touch(db, business_id)
    db.commit()
    return contact_out(contact)


def update_contact(db: Session, contact_id: int, data: ContactUpdate) -> ContactOut:
    contact = _get_live_contact(db, contact_id)
    sent = data.model_fields_set
    if (data.value is not None or "source_url" in sent) and contact.source != ContactSource.MANUAL:
        raise ConflictError(
            "Автоматично зібраний контакт не змінюється: додай правильне значення вручну, "
            "а цей контакт видали",
            code="contact_not_editable",
        )
    if data.value is not None:
        normalized = normalize_contact(contact.type, data.value)
        if normalized != contact.value_normalized:
            clash = db.scalar(select(Contact).where(
                Contact.business_id == contact.business_id, Contact.type == contact.type,
                Contact.value_normalized == normalized, Contact.id != contact.id))
            if clash is not None and clash.deleted_at is None:
                raise ConflictError("Такий контакт у цього бізнесу вже є",
                                    details={"contact_id": clash.id})
            if clash is not None:  # a deleted row holds the value: this contact takes it over
                db.delete(clash)
                db.flush()
            old = contact.value_normalized
            contact.value_normalized = normalized
            activity.log(db, contact.business_id, ActivityEntity.CONTACT, "updated",
                         entity_id=contact.id, field=contact.type, old=old, new=normalized)
        contact.value_raw = data.value[:500]
    if "source_url" in sent:
        contact.source_url = data.source_url
    if data.verified is not None and _set_verified(contact, data.verified):
        activity.log(db, contact.business_id, ActivityEntity.CONTACT,
                     "verified" if data.verified else "unverified",
                     entity_id=contact.id, field=contact.type, new=contact.value_normalized)
    if data.is_primary and _set_primary(db, contact):
        activity.log(db, contact.business_id, ActivityEntity.CONTACT, "primary",
                     entity_id=contact.id, field=contact.type, new=contact.value_normalized)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Такий контакт у цього бізнесу вже є") from exc
    touch(db, contact.business_id)
    db.commit()
    return contact_out(contact)


def delete_contact(db: Session, contact_id: int) -> None:
    contact = _get_live_contact(db, contact_id)
    contact.deleted_at = utcnow()
    contact.is_primary = False
    db.flush()
    ensure_primary(db, contact.business_id)  # another contact of the type becomes primary
    activity.log(db, contact.business_id, ActivityEntity.CONTACT, "deleted",
                 entity_id=contact.id, field=contact.type, old=contact.value_normalized)
    touch(db, contact.business_id)
    db.commit()
