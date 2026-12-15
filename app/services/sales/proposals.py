"""Commercial proposals: numbers, lines and totals, statuses with history, CRM effects.

- Number КП-<year>-<NNNN>: a counter per calendar year; (year, seq) is unique, so two
  proposals created at the same moment cannot get one number (the second retries).
- Only a draft is edited; every save names the revision it started from (an older one gets
  409 stale_revision). Totals are computed by money.totals() and stored at every save.
- Statuses follow ProposalStatus.TRANSITIONS; every change is kept in the history and the
  lead's activity. A sent proposal past its "valid until" date becomes EXPIRED by itself
  (actor "system") when proposals are read.
- CRM: sending moves a new deal to "Proposal" and the lead forward to "Переговори";
  accepting wins the deal (its amount = the proposal total) and makes the lead a "Клієнт".
  Never backwards, never for "Не контактувати" (a proposal cannot even be sent then).
"""
from datetime import date, timedelta
from typing import Iterable, Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models import Business, Category, DemoSite
from app.models.crm import ActivityEntity, CrmStatus
from app.models.mixins import utcnow
from app.models.sales import (
    Billing,
    Deal,
    DealStage,
    DiscountKind,
    ItemKind,
    Proposal,
    ProposalItem,
    ProposalStatus,
    ProposalStatusHistory,
    ServiceItem,
    ServiceKind,
    TaxMode,
)
from app.schemas.sales import (
    Choice,
    DealIn,
    HistoryOut,
    ItemIn,
    ItemOut,
    LeadSales,
    ProposalConvertIn,
    ProposalCreate,
    ProposalDemo,
    ProposalLead,
    ProposalList,
    ProposalOut,
    ProposalRow,
    ProposalStatusIn,
    ProposalUpdate,
    TotalsOut,
)
from app.services.crm import activity
from app.services.crm.common import get_lead, live_conditions
from app.services.publishing import client_link
from app.services.sales import deals as deal_service
from app.services.sales.common import ensure_ready, local_today, text_search
from app.services.sales.money import (
    MAX_TOTAL,
    Line,
    amount_in_words,
    convert,
    format_money,
    format_percent,
    format_quantity,
    line_total,
    totals,
)
from app.services.sales.settings import get_sales_settings
from app.workers.timeutil import as_utc

PREFIX = "КП"
NUMBER_ATTEMPTS = 5
# The button of a transition (to status -> label).
ACTION_LABELS = {
    ProposalStatus.SENT: "Позначити надісланою",
    ProposalStatus.ACCEPTED: "Клієнт прийняв",
    ProposalStatus.REJECTED: "Клієнт відмовився",
    ProposalStatus.EXPIRED: "Позначити простроченою",
    ProposalStatus.DRAFT: "Повернути в чернетку",
    ProposalStatus.CANCELLED: "Скасувати",
}
PROTECTED = (ProposalStatus.SENT, ProposalStatus.ACCEPTED)  # cannot be deleted
LOCKED_MESSAGE = ("Змінювати можна лише чернетку: поверни пропозицію в чернетку або "
                  "створи копію")
DNC_SEND = "Бізнес просив не контактувати: пропозицію не можна надіслати"


def make_number(year: int, seq: int) -> str:
    return f"{PREFIX}-{year}-{seq:04d}"


# ---------- reading ----------

def _get(db: Session, proposal_id: int) -> Proposal:
    ensure_ready(db)
    row = db.get(Proposal, proposal_id)
    if row is None:
        raise NotFoundError("Пропозицію не знайдено")
    return row


def _items(db: Session, proposal_id: int) -> list[ProposalItem]:
    return list(db.scalars(select(ProposalItem).where(ProposalItem.proposal_id == proposal_id)
                           .order_by(ProposalItem.position, ProposalItem.id)))


def item_out(item: ProposalItem, currency: str) -> ItemOut:
    return ItemOut(
        id=item.id, position=item.position, kind=item.kind, service_id=item.service_id,
        name=item.name, description=item.description, unit=item.unit,
        quantity_milli=item.quantity_milli, quantity_label=format_quantity(item.quantity_milli),
        unit_price_minor=item.unit_price_minor,
        unit_price_label=format_money(item.unit_price_minor, currency),
        discount_bp=item.discount_bp,
        discount_label=format_percent(item.discount_bp) if item.discount_bp else None,
        billing=item.billing, billing_label=Billing.LABELS.get(item.billing, item.billing),
        line_total_minor=item.line_total_minor,
        line_total_label=format_money(item.line_total_minor, currency))


def totals_out(row: Proposal) -> TotalsOut:
    monthly_total = row.monthly_minor + (row.monthly_tax_minor
                                         if row.tax_mode == TaxMode.ADDED else 0)
    money = {
        "base": row.subtotal_minor - row.discount_minor + row.extras_minor,
        "subtotal": row.subtotal_minor, "discount": row.discount_minor,
        "extras": row.extras_minor, "tax": row.tax_minor, "total": row.total_minor,
        "monthly": row.monthly_minor, "monthly_tax": row.monthly_tax_minor,
        "monthly_total": monthly_total,
    }
    labels = {key: format_money(value, row.currency) for key, value in money.items()}
    if row.discount_kind == DiscountKind.PERCENT and row.discount_value:
        labels["discount_rate"] = format_percent(row.discount_value)
    if row.tax_mode != TaxMode.NONE:
        labels["tax_rate"] = format_percent(row.tax_rate_bp)
    return TotalsOut(subtotal_minor=row.subtotal_minor, discount_minor=row.discount_minor,
                     extras_minor=row.extras_minor, tax_minor=row.tax_minor,
                     total_minor=row.total_minor, monthly_minor=row.monthly_minor,
                     monthly_tax_minor=row.monthly_tax_minor, monthly_total_minor=monthly_total,
                     labels=labels, total_in_words=amount_in_words(row.total_minor,
                                                                   row.currency))


def _history(db: Session, proposal_id: int) -> list[HistoryOut]:
    rows = db.scalars(select(ProposalStatusHistory)
                      .where(ProposalStatusHistory.proposal_id == proposal_id)
                      .order_by(ProposalStatusHistory.id.desc()))
    return [HistoryOut(
        id=r.id, from_status=r.from_status,
        from_label=ProposalStatus.LABELS.get(r.from_status) if r.from_status else None,
        to_status=r.to_status, to_label=ProposalStatus.LABELS.get(r.to_status, r.to_status),
        note=r.note, actor=r.actor, created_at=as_utc(r.created_at)) for r in rows]


def is_overdue(row: Proposal, today: date) -> bool:
    return bool(row.status in ProposalStatus.OPEN and row.valid_until
                and row.valid_until < today)


def _lead(db: Session, business_id: int) -> ProposalLead:
    business = db.get(Business, business_id)
    category = db.get(Category, business.category_id) if business and business.category_id \
        else None
    if business is None:
        return ProposalLead(id=business_id, name=f"Бізнес #{business_id}", crm_status="")
    return ProposalLead(id=business.id, name=business.name, city_name=business.city_name,
                        address=business.address, crm_status=business.crm_status,
                        category_name=category.name_uk if category else None)


def _demo(db: Session, demo_site_id: Optional[int], settings: Optional[Settings],
          origin: Optional[str]) -> Optional[ProposalDemo]:
    if not demo_site_id:
        return None
    demo = db.get(DemoSite, demo_site_id)
    if demo is None:
        return None
    if settings is None:
        return ProposalDemo(id=demo.id, title=demo.title)
    link = client_link.for_demo(db, settings, demo, origin)
    return ProposalDemo(id=demo.id, title=demo.title, share_url=link.url, link=link)


def proposal_out(db: Session, row: Proposal, *, settings: Optional[Settings] = None,
                 origin: Optional[str] = None) -> ProposalOut:
    today = local_today()
    deal = db.get(Deal, row.deal_id) if row.deal_id else None
    return ProposalOut(
        id=row.id, number=row.number, title=row.title, status=row.status,
        status_label=ProposalStatus.LABELS.get(row.status, row.status),
        editable=row.status in ProposalStatus.EDITABLE, is_overdue=is_overdue(row, today),
        transitions=[Choice(key=s, label=ACTION_LABELS[s])
                     for s in ProposalStatus.TRANSITIONS.get(row.status, ())],
        business=_lead(db, row.business_id),
        deal=deal_service.deals_out(db, [deal], today=today)[0] if deal else None,
        demo=_demo(db, row.demo_site_id, settings, origin), currency=row.currency,
        issued_on=row.issued_on, valid_until=row.valid_until, intro=row.intro,
        terms=row.terms, discount_kind=row.discount_kind, discount_value=row.discount_value,
        tax_mode=row.tax_mode, tax_label=row.tax_label, tax_rate_bp=row.tax_rate_bp,
        items=[item_out(i, row.currency) for i in _items(db, row.id)],
        totals=totals_out(row), history=_history(db, row.id), revision=row.revision,
        sent_at=as_utc(row.sent_at) if row.sent_at else None,
        decided_at=as_utc(row.decided_at) if row.decided_at else None,
        created_at=as_utc(row.created_at), updated_at=as_utc(row.updated_at))


def get_proposal(db: Session, proposal_id: int, *, settings: Optional[Settings] = None,
                 origin: Optional[str] = None) -> ProposalOut:
    row = _get(db, proposal_id)
    if expire_overdue(db, ids=[row.id]):
        db.refresh(row)
    return proposal_out(db, row, settings=settings, origin=origin)


def rows_out(db: Session, rows: list[Proposal]) -> list[ProposalRow]:
    today = local_today()
    names = dict(db.execute(select(Business.id, Business.name).where(
        Business.id.in_({r.business_id for r in rows}))).all()) if rows else {}
    out = []
    for r in rows:
        monthly = r.monthly_minor + (r.monthly_tax_minor if r.tax_mode == TaxMode.ADDED else 0)
        out.append(ProposalRow(
            id=r.id, number=r.number, title=r.title, business_id=r.business_id,
            business_name=names.get(r.business_id), status=r.status,
            status_label=ProposalStatus.LABELS.get(r.status, r.status), currency=r.currency,
            total_minor=r.total_minor, total_label=format_money(r.total_minor, r.currency),
            monthly_label=(format_money(monthly, r.currency) + " / міс.") if monthly else None,
            issued_on=r.issued_on, valid_until=r.valid_until, is_overdue=is_overdue(r, today),
            updated_at=as_utc(r.updated_at)))
    return out


def list_proposals(db: Session, *, status: Optional[str] = None, q: Optional[str] = None,
                   business_id: Optional[int] = None, deal_id: Optional[int] = None,
                   limit: int = 50, offset: int = 0) -> ProposalList:
    ensure_ready(db)
    expire_overdue(db)
    conditions = list(live_conditions())
    if business_id:
        conditions.append(Proposal.business_id == business_id)
    if deal_id:
        conditions.append(Proposal.deal_id == deal_id)
    if q and q.strip():
        conditions.append(text_search(q, Proposal.number, Proposal.title, Business.name))
    joined = select(Proposal).join(Business, Business.id == Proposal.business_id)
    counts = {s: 0 for s in ProposalStatus.ALL}
    for value, count in db.execute(
            select(Proposal.status, func.count(Proposal.id))
            .join(Business, Business.id == Proposal.business_id)
            .where(*conditions).group_by(Proposal.status)):
        counts[value] = count
    if status == "OPEN":
        conditions.append(Proposal.status.in_(ProposalStatus.OPEN))
    elif status:
        conditions.append(Proposal.status == status)
    base = joined.where(*conditions)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = list(db.scalars(base.order_by(Proposal.updated_at.desc(), Proposal.id.desc())
                           .limit(limit).offset(offset)))
    return ProposalList(items=rows_out(db, rows), total=total, counts=counts)


def lead_sales(db: Session, business_id: int) -> LeadSales:
    ensure_ready(db)
    business = get_lead(db, business_id)
    expire_overdue(db, business_id=business.id)
    rows = list(db.scalars(select(Proposal).where(Proposal.business_id == business.id)
                           .order_by(Proposal.updated_at.desc(), Proposal.id.desc())
                           .limit(50)))
    blocked = deal_service.DNC_MESSAGE if business.crm_status == CrmStatus.DO_NOT_CONTACT \
        else None
    return LeadSales(business_id=business.id, deals=deal_service.lead_deals(db, business.id),
                     proposals=rows_out(db, rows), blocked_reason=blocked)


# ---------- writing helpers ----------

def _assign_number(db: Session, row: Proposal) -> None:
    """Flush the new proposal with the next free number of its year."""
    for _ in range(NUMBER_ATTEMPTS):
        last = db.scalar(select(func.max(Proposal.seq)).where(Proposal.year == row.year)) or 0
        row.seq = last + 1
        row.number = make_number(row.year, row.seq)
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            return
        except IntegrityError:
            continue  # another proposal took the number meanwhile
    raise ConflictError("Не вдалося видати номер пропозиції: спробуй ще раз",
                        code="number_conflict")


def _lines(items: Iterable) -> list[Line]:
    return [Line(kind=i.kind, billing=i.billing, quantity_milli=i.quantity_milli,
                 unit_price_minor=i.unit_price_minor, discount_bp=i.discount_bp) for i in items]


def _apply_totals(row: Proposal, items: Iterable) -> None:
    if row.discount_kind == DiscountKind.PERCENT and row.discount_value > 10000:
        raise ValidationAppError("Знижка не може бути більшою за 100 %")
    if row.discount_kind == DiscountKind.NONE:
        row.discount_value = 0
    result = totals(_lines(items), discount_kind=row.discount_kind,
                    discount_value=row.discount_value, tax_mode=row.tax_mode,
                    tax_rate_bp=row.tax_rate_bp)
    row.subtotal_minor = result.subtotal
    row.discount_minor = result.discount
    row.extras_minor = result.extras
    row.tax_minor = result.tax
    row.total_minor = result.total
    row.monthly_minor = result.monthly
    row.monthly_tax_minor = result.monthly_tax


def _save_items(db: Session, proposal_id: int, items: list[ItemIn]) -> list[ProposalItem]:
    for old in _items(db, proposal_id):
        db.delete(old)
    db.flush()
    rows = []
    for position, item in enumerate(items):
        row = ProposalItem(
            proposal_id=proposal_id, position=position, kind=item.kind,
            service_id=item.service_id, name=item.name, description=item.description,
            unit=item.unit, quantity_milli=item.quantity_milli,
            unit_price_minor=item.unit_price_minor, discount_bp=item.discount_bp,
            billing=item.billing,
            line_total_minor=line_total(item.quantity_milli, item.unit_price_minor,
                                        item.discount_bp))
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def items_from_services(db: Session, service_ids: list[int], currency: str,
                        rates: dict) -> list[ItemIn]:
    if not service_ids:
        return []
    found = {s.id: s for s in db.scalars(select(ServiceItem).where(
        ServiceItem.id.in_(set(service_ids))))}
    out = []
    for service_id in service_ids:
        service = found.get(service_id)
        if service is None:
            raise ValidationAppError("Послугу з каталогу не знайдено", code="service_missing")
        description = service.description or ""
        includes = [str(x) for x in (service.includes or []) if str(x).strip()]
        if includes:
            description = "\n".join([description] + [f"• {x}" for x in includes]).strip()
        out.append(ItemIn(
            kind=ItemKind.EXTRA if service.kind == ServiceKind.EXTRA else ItemKind.SERVICE,
            service_id=service.id, name=service.name, description=description[:2000] or None,
            unit=service.unit, quantity_milli=1000,
            unit_price_minor=convert(service.price_minor, service.currency, currency, rates),
            billing=service.billing))
    return out


def _check_demo(db: Session, business_id: int, demo_site_id: Optional[int]) -> None:
    if demo_site_id is None:
        return
    owner = db.scalar(select(DemoSite.business_id).where(DemoSite.id == demo_site_id))
    if owner != business_id:
        raise ValidationAppError("Демо-сайт не знайдено або він для іншого бізнесу")


def _check_deal(db: Session, business_id: int, deal_id: int) -> Deal:
    deal = db.get(Deal, deal_id)
    if deal is None or deal.business_id != business_id:
        raise ValidationAppError("Угоду не знайдено або вона для іншого бізнесу")
    return deal


def _latest_demo(db: Session, business_id: int) -> Optional[int]:
    return db.scalar(select(DemoSite.id).where(DemoSite.business_id == business_id)
                     .order_by(DemoSite.updated_at.desc(), DemoSite.id.desc()).limit(1))


def _pick_deal(db: Session, business: Business, deal_id: Optional[int], create: bool,
               currency: str) -> Optional[Deal]:
    if deal_id:
        deal = _check_deal(db, business.id, deal_id)
    elif create:
        deal = deal_service.open_deal(db, business.id) or deal_service.create_deal(
            db, DealIn(business_id=business.id, stage=DealStage.PROPOSAL, currency=currency),
            commit=False, update_crm=False)
    else:
        return None
    if deal.stage == DealStage.NEW:
        deal_service.move_stage(db, deal, DealStage.PROPOSAL, update_crm=False)
    return deal


def _sync_deal(db: Session, row: Proposal) -> None:
    """The open deal shows the total of its last changed proposal."""
    if not row.deal_id:
        return
    deal = db.get(Deal, row.deal_id)
    if deal is None or deal.stage not in DealStage.OPEN:
        return
    deal.amount_minor = row.total_minor
    deal.currency = row.currency
    deal.updated_at = utcnow()


def _history_row(db: Session, row: Proposal, old: Optional[str], new: str, *,
                 note: Optional[str] = None, actor: str = "user") -> None:
    db.add(ProposalStatusHistory(proposal_id=row.id, from_status=old, to_status=new,
                                 note=note, actor=actor))


def _bump_revision(db: Session, row: Proposal, revision: int) -> None:
    """Conditional UPDATE: the draft must still be at `revision` (else 409)."""
    if row.status not in ProposalStatus.EDITABLE:
        raise ConflictError(LOCKED_MESSAGE, code="proposal_locked")
    result = db.execute(update(Proposal).where(
        Proposal.id == row.id, Proposal.revision == revision,
        Proposal.status.in_(ProposalStatus.EDITABLE))
        .values(revision=Proposal.revision + 1, updated_at=utcnow())
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        db.refresh(row)
        if row.status not in ProposalStatus.EDITABLE:
            raise ConflictError(LOCKED_MESSAGE, code="proposal_locked")
        raise ConflictError("Пропозицію вже змінили в іншій вкладці: онови сторінку",
                            code="stale_revision", details={"revision": row.revision})
    db.expire(row)


# ---------- create / edit ----------

def create_proposal(db: Session, data: ProposalCreate) -> Proposal:
    ensure_ready(db)
    business = get_lead(db, data.business_id)
    deal_service.ensure_not_dnc(business)
    conf = get_sales_settings(db)
    currency = data.currency or conf.default_currency
    items = items_from_services(db, data.service_ids, currency, conf.rates) + list(data.items)
    if len(items) > 100:
        raise ValidationAppError("Не більше 100 позицій у пропозиції")
    demo_id = data.demo_site_id
    if demo_id is not None:
        _check_demo(db, business.id, demo_id)
    else:
        demo_id = _latest_demo(db, business.id)
    deal = _pick_deal(db, business, data.deal_id, data.create_deal, currency)
    today = local_today()
    title = data.title or f"Комерційна пропозиція для «{business.name}»"[:200]
    row = Proposal(
        year=today.year, business_id=business.id, deal_id=deal.id if deal else None,
        demo_site_id=demo_id, title=title[:200], status=ProposalStatus.DRAFT,
        currency=currency, issued_on=today,
        valid_until=today + timedelta(days=conf.validity_days), intro=conf.intro or None,
        terms=conf.terms or None, discount_kind=DiscountKind.NONE, discount_value=0,
        tax_mode=conf.tax_mode, tax_label=conf.tax_label, tax_rate_bp=conf.tax_rate_bp,
        revision=1)
    _apply_totals(row, items)
    _assign_number(db, row)
    _save_items(db, row.id, items)
    _history_row(db, row, None, ProposalStatus.DRAFT)
    activity.log(db, business.id, ActivityEntity.PROPOSAL, "created", entity_id=row.id,
                 new=row.number)
    _sync_deal(db, row)
    db.commit()
    return row


def update_proposal(db: Session, proposal_id: int, data: ProposalUpdate) -> Proposal:
    row = _get(db, proposal_id)
    _bump_revision(db, row, data.revision)
    fields = data.model_fields_set
    for name in ("title", "currency", "issued_on", "discount_kind", "discount_value",
                 "tax_mode", "tax_label", "tax_rate_bp"):
        value = getattr(data, name)
        if name in fields and value is not None:
            setattr(row, name, value)
    if "tax_label" in fields and data.tax_label is not None:
        row.tax_label = " ".join(data.tax_label.split()) or "ПДВ"
    if "valid_until" in fields:
        row.valid_until = data.valid_until
    for name in ("intro", "terms"):
        if name in fields:
            setattr(row, name, (getattr(data, name) or "").strip() or None)
    if "demo_site_id" in fields and data.demo_site_id is not None:
        demo_id = data.demo_site_id or None
        _check_demo(db, row.business_id, demo_id)
        row.demo_site_id = demo_id
    if "deal_id" in fields and data.deal_id is not None:
        row.deal_id = _check_deal(db, row.business_id, data.deal_id).id if data.deal_id \
            else None
    if row.valid_until and row.valid_until < row.issued_on:
        db.rollback()
        raise ValidationAppError("«Дійсна до» не може бути раніше дати пропозиції")
    if row.discount_kind == DiscountKind.AMOUNT and row.discount_value > MAX_TOTAL:
        db.rollback()
        raise ValidationAppError("Знижка завелика")
    try:
        if data.items is not None:
            _apply_totals(row, data.items)
            _save_items(db, row.id, data.items)
        else:
            _apply_totals(row, _items(db, row.id))
    except ValidationAppError:
        db.rollback()
        raise
    _sync_deal(db, row)
    db.commit()
    return row


def convert_proposal(db: Session, proposal_id: int, data: ProposalConvertIn) -> Proposal:
    """Recalculate every price (and a fixed discount) into another currency at the rates of
    the sales settings."""
    row = _get(db, proposal_id)
    rates = get_sales_settings(db).rates
    source, target = row.currency, data.currency
    _bump_revision(db, row, data.revision)
    if source == target:
        db.commit()
        return row
    try:
        items = _items(db, row.id)
        for item in items:
            item.unit_price_minor = convert(item.unit_price_minor, source, target, rates)
            item.line_total_minor = line_total(item.quantity_milli, item.unit_price_minor,
                                               item.discount_bp)
        if row.discount_kind == DiscountKind.AMOUNT:
            row.discount_value = convert(row.discount_value, source, target, rates)
        row.currency = target
        _apply_totals(row, items)
    except ValidationAppError:
        db.rollback()
        raise
    _sync_deal(db, row)
    db.commit()
    return row


# ---------- statuses ----------

def _set_status(db: Session, row: Proposal, new: str, *, note: Optional[str] = None,
                actor: str = "user", extra: Optional[dict] = None) -> bool:
    current = row.status
    values = {"status": new, "updated_at": utcnow(), **(extra or {})}
    result = db.execute(update(Proposal).where(Proposal.id == row.id,
                                               Proposal.status == current)
                        .values(values).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        return False
    _history_row(db, row, current, new, note=note, actor=actor)
    activity.log(db, row.business_id, ActivityEntity.PROPOSAL, "status", entity_id=row.id,
                 field=row.number, old=current, new=new, actor=actor)
    db.expire(row)
    return True


def change_status(db: Session, proposal_id: int, data: ProposalStatusIn) -> Proposal:
    return change_status_with_follow_up(db, proposal_id, data)[0]


def change_status_with_follow_up(db: Session, proposal_id: int, data: ProposalStatusIn):
    """(the proposal, the stage 12.4 follow-up of SENT or None)."""
    row = _get(db, proposal_id)
    if expire_overdue(db, ids=[row.id]):
        db.refresh(row)
    current, new = row.status, data.status
    if data.expected_status is not None and current != data.expected_status:
        raise ConflictError(
            f"Статус уже змінився: «{ProposalStatus.LABELS.get(current, current)}». "
            "Онови сторінку", code="stale_status")
    if current == new:
        return row, None
    if new not in ProposalStatus.TRANSITIONS.get(current, ()):
        raise ConflictError(
            f"З «{ProposalStatus.LABELS[current]}» не можна перейти в "
            f"«{ProposalStatus.LABELS[new]}»", code="invalid_transition")
    business = db.get(Business, row.business_id)
    now = utcnow()
    extra: dict = {}
    if new == ProposalStatus.SENT:
        if business is not None and business.crm_status == CrmStatus.DO_NOT_CONTACT:
            raise ConflictError(DNC_SEND, code="do_not_contact")
        if not _items(db, row.id):
            raise ValidationAppError("Додай хоча б одну позицію, перш ніж надсилати")
        today = local_today()
        extra["sent_at"] = now
        extra["decided_at"] = None
        if row.valid_until is None or row.valid_until < today:
            extra["valid_until"] = today + timedelta(days=get_sales_settings(db).validity_days)
    elif new in (ProposalStatus.ACCEPTED, ProposalStatus.REJECTED, ProposalStatus.EXPIRED,
                 ProposalStatus.CANCELLED):
        extra["decided_at"] = now
    elif new == ProposalStatus.DRAFT:
        extra["decided_at"] = None
    if not _set_status(db, row, new, note=data.note, extra=extra):
        db.rollback()
        raise ConflictError("Статус змінили одночасно: онови сторінку", code="stale_status")
    _after_status(db, row, new, update_crm=data.update_crm)
    follow = None
    if new == ProposalStatus.SENT and (data.record_interaction or data.follow_up_days):
        from app.services.workflow.followup import record_sent

        db.refresh(row)
        try:
            follow = record_sent(db, row, record_interaction=data.record_interaction,
                                 follow_up_days=data.follow_up_days, channel=data.channel,
                                 tz_offset=data.tz_offset,
                                 total_label=format_money(row.total_minor, row.currency))
        except Exception:
            db.rollback()  # the status, the history and the follow-up go together
            raise
    db.commit()
    return row, follow


def send_preview(db: Session, proposal_id: int, *, tz_offset: Optional[int] = None):
    """Stage 12.4: what «Позначити надісланою» will do (read only)."""
    from app.services.workflow.followup import preview

    row = _get(db, proposal_id)
    if expire_overdue(db, ids=[row.id]):
        db.refresh(row)
    return preview(db, row, db.get(Business, row.business_id), tz_offset=tz_offset,
                   has_items=bool(_items(db, row.id)))


def _after_status(db: Session, row: Proposal, new: str, *, update_crm: bool) -> None:
    deal = db.get(Deal, row.deal_id) if row.deal_id else None
    if new == ProposalStatus.SENT:
        if deal is not None and deal.stage == DealStage.NEW:
            deal_service.move_stage(db, deal, DealStage.PROPOSAL, update_crm=False)
        _sync_deal(db, row)
        if update_crm:
            deal_service.crm_forward(db, row.business_id, CrmStatus.NEGOTIATION)
    elif new == ProposalStatus.ACCEPTED:
        if deal is not None and deal.stage in DealStage.OPEN:
            deal.amount_minor = row.total_minor
            deal.currency = row.currency
            db.flush()
            deal_service.move_stage(db, deal, DealStage.WON, update_crm=False)
        if update_crm:
            deal_service.crm_forward(db, row.business_id, CrmStatus.CLIENT)


def expire_overdue(db: Session, *, ids: Optional[list[int]] = None,
                   business_id: Optional[int] = None) -> int:
    """Sent proposals past "valid until" become EXPIRED (actor "system")."""
    today = local_today()
    conditions = [Proposal.status == ProposalStatus.SENT, Proposal.valid_until.is_not(None),
                  Proposal.valid_until < today]
    if ids is not None:
        conditions.append(Proposal.id.in_(ids))
    if business_id is not None:
        conditions.append(Proposal.business_id == business_id)
    changed = 0
    for row in list(db.scalars(select(Proposal).where(*conditions).limit(500))):
        if _set_status(db, row, ProposalStatus.EXPIRED, actor="system",
                       note=f"Термін дії минув {row.valid_until:%d.%m.%Y}",
                       extra={"decided_at": utcnow()}):
            changed += 1
    if changed:
        db.commit()
    return changed


# ---------- delete / duplicate ----------

def delete_proposal(db: Session, proposal_id: int) -> None:
    row = _get(db, proposal_id)
    if row.status in PROTECTED:
        raise ConflictError("Надіслану чи прийняту пропозицію не видаляють: спершу скасуй її",
                            code="proposal_locked")
    activity.log(db, row.business_id, ActivityEntity.PROPOSAL, "deleted", entity_id=row.id,
                 old=row.number)
    db.delete(row)
    db.commit()


def duplicate_proposal(db: Session, proposal_id: int) -> Proposal:
    source = _get(db, proposal_id)
    business = get_lead(db, source.business_id)
    deal_service.ensure_not_dnc(business)
    conf = get_sales_settings(db)
    deal = db.get(Deal, source.deal_id) if source.deal_id else None
    if deal is None or deal.stage not in DealStage.OPEN:
        deal = _pick_deal(db, business, None, True, source.currency)
    today = local_today()
    row = Proposal(
        year=today.year, business_id=business.id, deal_id=deal.id if deal else None,
        demo_site_id=source.demo_site_id, title=source.title, status=ProposalStatus.DRAFT,
        currency=source.currency, issued_on=today,
        valid_until=today + timedelta(days=conf.validity_days), intro=source.intro,
        terms=source.terms, discount_kind=source.discount_kind,
        discount_value=source.discount_value, tax_mode=source.tax_mode,
        tax_label=source.tax_label, tax_rate_bp=source.tax_rate_bp, revision=1)
    items = [ItemIn(kind=i.kind, service_id=i.service_id, name=i.name,
                    description=i.description, unit=i.unit, quantity_milli=i.quantity_milli,
                    unit_price_minor=i.unit_price_minor, discount_bp=i.discount_bp,
                    billing=i.billing) for i in _items(db, source.id)]
    _apply_totals(row, items)
    _assign_number(db, row)
    _save_items(db, row.id, items)
    _history_row(db, row, None, ProposalStatus.DRAFT, note=f"Копія {source.number}")
    activity.log(db, business.id, ActivityEntity.PROPOSAL, "created", entity_id=row.id,
                 new=row.number)
    _sync_deal(db, row)
    db.commit()
    return row


# ---------- merging duplicates ----------

def move_sales(db: Session, *, keep_id: int, drop_id: int) -> int:
    """Deals and proposals of a merged lead move to the lead that stays."""
    moved = 0
    for model in (Deal, Proposal):
        result = db.execute(update(model).where(model.business_id == drop_id)
                            .values(business_id=keep_id)
                            .execution_options(synchronize_session=False))
        moved += result.rowcount or 0
    return moved
