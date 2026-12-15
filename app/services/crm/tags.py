"""Tags of leads (stage 11.1): the tag list, tags on a lead, bulk add / remove.

A tag is only a label: it never changes the CRM status, the priority, the website status
or the score. Adding / removing a tag on a lead is written to the lead's activity log.
Limits keep the UI usable: 200 tags, 20 tags per lead, names of 1-40 characters,
unique without regard to case and repeated spaces.
"""
from typing import Optional

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.database.readiness import tables_ready
from app.models import ActivityLog, Business, BusinessTag, Tag
from app.models.crm import ActivityEntity
from app.models.mixins import utcnow
from app.schemas.crm import (
    BulkResult,
    LeadTagAdd,
    TagCreate,
    TagInfo,
    TagOut,
    TagUpdate,
)
from app.services.crm import activity
from app.services.crm.common import get_lead, live_conditions

MAX_TAGS = 200
MAX_PER_LEAD = 20
CHUNK = 500
# The colours of app.schemas.crm.TagColorValue, in the order of the colour picker.
TAG_COLOR_LABELS = {
    "gray": "Сірий", "blue": "Синій", "green": "Зелений", "yellow": "Жовтий",
    "orange": "Помаранчевий", "red": "Червоний", "purple": "Фіолетовий", "pink": "Рожевий",
    "teal": "Бірюзовий",
}


def normalize(name: str) -> str:
    return " ".join((name or "").split()).casefold()


def _ensure(db: Session) -> None:
    from app.services.scoring.service import ensure_ready  # same schema check (0008)

    ensure_ready(db)


def tag_out(tag: Tag) -> TagOut:
    return TagOut(id=tag.id, name=tag.name, color=tag.color or "gray")


def tags_for(db: Session, ids: list[int]) -> dict[int, list[TagOut]]:
    """{business_id: [tags by name]}; empty before migration 0008."""
    if not ids or not tables_ready(db):
        return {}
    result: dict[int, list[TagOut]] = {}
    for business_id, tag in db.execute(
            select(BusinessTag.business_id, Tag)
            .join(Tag, Tag.id == BusinessTag.tag_id)
            .where(BusinessTag.business_id.in_(ids))
            .order_by(BusinessTag.business_id, Tag.name_normalized)):
        result.setdefault(business_id, []).append(tag_out(tag))
    return result


def list_tags(db: Session) -> list[TagInfo]:
    _ensure(db)
    counts = dict(db.execute(
        select(BusinessTag.tag_id, func.count(BusinessTag.business_id))
        .join(Business, Business.id == BusinessTag.business_id)
        .where(*live_conditions()).group_by(BusinessTag.tag_id)).all())
    return [TagInfo(id=t.id, name=t.name, color=t.color or "gray", leads=counts.get(t.id, 0),
                    created_at=t.created_at)
            for t in db.scalars(select(Tag).order_by(Tag.name_normalized))]


def _get(db: Session, tag_id: int) -> Tag:
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise NotFoundError("Мітку не знайдено")
    return tag


def _by_name(db: Session, name: str) -> Optional[Tag]:
    return db.scalar(select(Tag).where(Tag.name_normalized == normalize(name)))


def create_tag(db: Session, data: TagCreate, *, commit: bool = True) -> Tag:
    _ensure(db)
    if _by_name(db, data.name) is not None:
        raise ConflictError(f"Мітка «{data.name}» уже є", code="tag_exists")
    if (db.scalar(select(func.count(Tag.id))) or 0) >= MAX_TAGS:
        raise ValidationAppError(f"Можна мати до {MAX_TAGS} міток: видали непотрібні")
    tag = Tag(name=data.name, name_normalized=normalize(data.name), color=data.color)
    db.add(tag)
    db.flush()
    if commit:
        db.commit()
    return tag


def update_tag(db: Session, tag_id: int, data: TagUpdate) -> TagInfo:
    _ensure(db)
    tag = _get(db, tag_id)
    if data.name is not None and data.name != tag.name:
        other = _by_name(db, data.name)
        if other is not None and other.id != tag.id:
            raise ConflictError(f"Мітка «{data.name}» уже є", code="tag_exists")
        tag.name = data.name
        tag.name_normalized = normalize(data.name)
    if data.color is not None:
        tag.color = data.color
    tag.updated_at = utcnow()
    db.commit()
    return next(t for t in list_tags(db) if t.id == tag.id)


def delete_tag(db: Session, tag_id: int) -> int:
    """Removes the tag and its links (the leads themselves stay). Each lead that had it
    gets one history entry. Returns the number of leads."""
    _ensure(db)
    tag = _get(db, tag_id)
    ids = list(db.scalars(select(BusinessTag.business_id).where(BusinessTag.tag_id == tag.id)))
    now = utcnow()
    for start in range(0, len(ids), CHUNK):
        db.execute(insert(ActivityLog), [
            {"business_id": business_id, "entity_type": ActivityEntity.TAG,
             "entity_id": tag.id, "action": "removed", "field": None, "old_value": tag.name,
             "new_value": None, "actor": "tag_deleted", "created_at": now}
            for business_id in ids[start:start + CHUNK]])
    db.execute(delete(BusinessTag).where(BusinessTag.tag_id == tag.id))
    db.delete(tag)
    db.commit()
    return len(ids)


# ---------- tags on a lead ----------

def lead_tags(db: Session, business_id: int) -> list[TagOut]:
    return tags_for(db, [business_id]).get(business_id, [])


def _link(db: Session, business_id: int, tag: Tag, *, check: bool = True) -> bool:
    if check and db.get(BusinessTag, (business_id, tag.id)) is not None:
        return False
    db.add(BusinessTag(business_id=business_id, tag_id=tag.id))
    activity.log(db, business_id, ActivityEntity.TAG, "added", entity_id=tag.id, new=tag.name)
    return True


def add_to_lead(db: Session, business_id: int, data: LeadTagAdd) -> list[TagOut]:
    _ensure(db)
    business = get_lead(db, business_id)
    if data.tag_id is not None:
        tag = _get(db, data.tag_id)
    elif data.name:
        tag = _by_name(db, data.name) or create_tag(db, TagCreate(name=data.name,
                                                                  color=data.color),
                                                    commit=False)
    else:
        raise ValidationAppError("Вкажи мітку")
    if db.get(BusinessTag, (business.id, tag.id)) is None:
        count = db.scalar(select(func.count()).select_from(BusinessTag)
                          .where(BusinessTag.business_id == business.id)) or 0
        if count >= MAX_PER_LEAD:
            db.rollback()
            raise ValidationAppError(f"У ліда може бути до {MAX_PER_LEAD} міток")
        _link(db, business.id, tag)
    db.commit()
    return lead_tags(db, business.id)


def remove_from_lead(db: Session, business_id: int, tag_id: int) -> list[TagOut]:
    _ensure(db)
    business = get_lead(db, business_id)
    tag = _get(db, tag_id)
    link = db.get(BusinessTag, (business.id, tag.id))
    if link is not None:
        db.delete(link)
        activity.log(db, business.id, ActivityEntity.TAG, "removed", entity_id=tag.id,
                     old=tag.name)
        db.commit()
    return lead_tags(db, business.id)


def bulk(db: Session, ids: list[int], tag_id: int, action: str) -> BulkResult:
    """Add or remove one tag for up to 5000 leads in one transaction. A tag is not a
    contact action, so "do not contact" leads are tagged too."""
    _ensure(db)
    tag = _get(db, tag_id)
    result = BulkResult(requested=len(ids))
    found = 0
    for start in range(0, len(ids), CHUNK):
        chunk = ids[start:start + CHUNK]
        live = list(db.scalars(select(Business.id).where(Business.id.in_(chunk),
                                                         *live_conditions())))
        found += len(live)
        have = set(db.scalars(select(BusinessTag.business_id).where(
            BusinessTag.tag_id == tag.id, BusinessTag.business_id.in_(live))))
        if action == "add":
            counts = dict(db.execute(
                select(BusinessTag.business_id, func.count())
                .where(BusinessTag.business_id.in_(live))
                .group_by(BusinessTag.business_id)).all())
            for business_id in live:
                if business_id in have or counts.get(business_id, 0) >= MAX_PER_LEAD:
                    result.unchanged += 1
                    continue
                _link(db, business_id, tag, check=False)  # `have` is the check
                result.updated += 1
        else:
            for business_id in live:
                if business_id not in have:
                    result.unchanged += 1
                    continue
                db.execute(delete(BusinessTag).where(BusinessTag.business_id == business_id,
                                                     BusinessTag.tag_id == tag.id))
                activity.log(db, business_id, ActivityEntity.TAG, "removed",
                             entity_id=tag.id, old=tag.name)
                result.updated += 1
        db.flush()
    result.not_found = len(ids) - found
    db.commit()
    return result


def move_tags(db: Session, *, keep_id: int, drop_id: int) -> int:
    """Merge (deduplication): the tags of the merged lead move to the one that stays.
    Works only when migration 0008 is applied; returns the number of moved tags."""
    if not tables_ready(db):
        return 0
    have = set(db.scalars(select(BusinessTag.tag_id).where(BusinessTag.business_id == keep_id)))
    moved = 0
    for tag_id in db.scalars(select(BusinessTag.tag_id).where(BusinessTag.business_id == drop_id)):
        if tag_id not in have:
            db.add(BusinessTag(business_id=keep_id, tag_id=tag_id))
            moved += 1
    db.execute(delete(BusinessTag).where(BusinessTag.business_id == drop_id))
    db.flush()
    return moved
