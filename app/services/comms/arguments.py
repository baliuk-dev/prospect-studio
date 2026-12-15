"""The sales argument library: selling points and answers to objections, per niche
(category) or for every niche (category_id NULL)."""
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationAppError
from app.models import Category, SalesArgument
from app.models.communications import ArgumentKind
from app.models.mixins import utcnow
from app.schemas.comms import ArgumentIn, ArgumentOut, ArgumentUpdate
from app.services.comms.common import ensure_ready
from app.workers.timeutil import as_utc

MAX_ARGUMENTS = 1000


def _outs(db: Session, rows) -> list[ArgumentOut]:
    rows = list(rows)
    ids = {row.category_id for row in rows if row.category_id}
    names = dict(db.execute(select(Category.id, Category.name_uk)
                            .where(Category.id.in_(ids))).all()) if ids else {}
    return [ArgumentOut(
        id=row.id, kind=row.kind, category_id=row.category_id,
        category_name=names.get(row.category_id), title=row.title, body=row.body,
        is_active=row.is_active, position=row.position, created_at=as_utc(row.created_at),
        updated_at=as_utc(row.updated_at)) for row in rows]


def _get(db: Session, argument_id: int) -> SalesArgument:
    ensure_ready(db)
    row = db.get(SalesArgument, argument_id)
    if row is None:
        raise NotFoundError("Аргумент не знайдено")
    return row


def list_arguments(db: Session, *, category_id: Optional[int] = None,
                   only_category: bool = False, kind: Optional[str] = None,
                   active_only: bool = False, limit: Optional[int] = None
                   ) -> list[ArgumentOut]:
    """category_id given: that niche's items first, then the common ones (unless
    only_category). No category_id: everything."""
    ensure_ready(db)
    statement = select(SalesArgument)
    if category_id is not None:
        condition = SalesArgument.category_id == category_id
        if not only_category:
            condition = condition | SalesArgument.category_id.is_(None)
        statement = statement.where(condition)
    if kind:
        statement = statement.where(SalesArgument.kind == kind)
    if active_only:
        statement = statement.where(SalesArgument.is_active.is_(True))
    statement = statement.order_by(SalesArgument.category_id.is_(None),
                                   SalesArgument.category_id, SalesArgument.kind,
                                   SalesArgument.position, SalesArgument.id)
    if limit:
        statement = statement.limit(limit)
    return _outs(db, db.scalars(statement))


def _check_category(db: Session, category_id: Optional[int]) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise ValidationAppError("Категорію не знайдено")


def create_argument(db: Session, data: ArgumentIn) -> ArgumentOut:
    ensure_ready(db)
    if (db.scalar(select(func.count(SalesArgument.id))) or 0) >= MAX_ARGUMENTS:
        raise ValidationAppError(f"Можна мати до {MAX_ARGUMENTS} аргументів")
    _check_category(db, data.category_id)
    position = (db.scalar(select(func.max(SalesArgument.position))) or 0) + 1
    row = SalesArgument(kind=data.kind, category_id=data.category_id, title=data.title,
                        body=data.body, is_active=data.is_active, position=position)
    db.add(row)
    db.commit()
    return _outs(db, [row])[0]


def update_argument(db: Session, argument_id: int, data: ArgumentUpdate) -> ArgumentOut:
    row = _get(db, argument_id)
    sent = data.model_fields_set
    if "category_id" in sent:
        _check_category(db, data.category_id)
        row.category_id = data.category_id
    for name in ("kind", "title", "body", "is_active", "position"):
        value = getattr(data, name)
        if value is not None:
            setattr(row, name, value)
    if row.kind not in ArgumentKind.ALL:
        raise ValidationAppError("Невідомий тип")
    row.updated_at = utcnow()
    db.commit()
    return _outs(db, [row])[0]


def delete_argument(db: Session, argument_id: int) -> None:
    row = _get(db, argument_id)
    db.delete(row)
    db.commit()
