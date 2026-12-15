"""The service catalog: single services and packages with a price (minor units).

A proposal copies the name, the description and the price of a catalog entry into its own
line, so changing or deleting an entry never changes a proposal that already exists.
"""
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationAppError
from app.models import Category
from app.models.sales import Billing, ProposalItem, ServiceItem, ServiceKind
from app.schemas.sales import ServiceIn, ServiceOut, ServiceUpdate
from app.services.sales.common import ensure_ready
from app.services.sales.money import format_money
from app.workers.timeutil import as_utc


def price_label(price_minor: int, currency: str, billing: str) -> str:
    label = format_money(price_minor, currency)
    return f"{label} / міс." if billing == Billing.MONTHLY else label


def _categories(db: Session, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return dict(db.execute(select(Category.id, Category.name_uk)
                           .where(Category.id.in_(ids))).all())


def service_out(row: ServiceItem, categories: dict[int, str]) -> ServiceOut:
    return ServiceOut(
        id=row.id, kind=row.kind, kind_label=ServiceKind.LABELS.get(row.kind, row.kind),
        name=row.name, description=row.description,
        includes=[str(x) for x in (row.includes or []) if str(x).strip()],
        unit=row.unit, price_minor=row.price_minor,
        price_label=price_label(row.price_minor, row.currency, row.billing),
        currency=row.currency, billing=row.billing,
        billing_label=Billing.LABELS.get(row.billing, row.billing),
        category_id=row.category_id, category_name=categories.get(row.category_id),
        is_active=bool(row.is_active), position=row.position,
        created_at=as_utc(row.created_at), updated_at=as_utc(row.updated_at))


def list_services(db: Session, *, active_only: bool = False) -> list[ServiceOut]:
    ensure_ready(db)
    statement = select(ServiceItem)
    if active_only:
        statement = statement.where(ServiceItem.is_active.is_(True))
    rows = list(db.scalars(statement.order_by(ServiceItem.is_active.desc(),
                                              ServiceItem.position,
                                              func.lower(ServiceItem.name), ServiceItem.id)))
    categories = _categories(db, (r.category_id for r in rows))
    return [service_out(r, categories) for r in rows]


def get_row(db: Session, service_id: int) -> ServiceItem:
    ensure_ready(db)
    row = db.get(ServiceItem, service_id)
    if row is None:
        raise NotFoundError("Послугу не знайдено")
    return row


def get_service(db: Session, service_id: int) -> ServiceOut:
    row = get_row(db, service_id)
    return service_out(row, _categories(db, [row.category_id]))


def _check_category(db: Session, category_id: Optional[int]) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise ValidationAppError("Категорію не знайдено")


def create_service(db: Session, data: ServiceIn) -> ServiceOut:
    ensure_ready(db)
    _check_category(db, data.category_id)
    row = ServiceItem(kind=data.kind, name=data.name, description=data.description,
                      includes=data.includes if data.kind == ServiceKind.PACKAGE else [],
                      unit=data.unit, price_minor=data.price_minor, currency=data.currency,
                      billing=data.billing, category_id=data.category_id,
                      is_active=data.is_active, position=data.position)
    db.add(row)
    db.commit()
    return get_service(db, row.id)


def update_service(db: Session, service_id: int, data: ServiceUpdate) -> ServiceOut:
    row = get_row(db, service_id)
    fields = data.model_fields_set
    for name in ("kind", "name", "unit", "price_minor", "currency", "billing", "is_active",
                 "position"):
        value = getattr(data, name)
        if name in fields and value is not None:
            setattr(row, name, value)
    if "description" in fields:
        row.description = data.description
    if "includes" in fields:
        row.includes = data.includes or []
    if "category_id" in fields:
        _check_category(db, data.category_id)
        row.category_id = data.category_id
    if row.kind != ServiceKind.PACKAGE:
        row.includes = []
    db.commit()
    return get_service(db, row.id)


def delete_service(db: Session, service_id: int) -> None:
    """Proposals keep their copies of the line (proposal_items.service_id becomes NULL)."""
    row = get_row(db, service_id)
    db.execute(update(ProposalItem).where(ProposalItem.service_id == row.id)
               .values(service_id=None).execution_options(synchronize_session=False))
    db.delete(row)
    db.commit()
