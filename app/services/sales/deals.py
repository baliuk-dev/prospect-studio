"""Deals: one sale to one lead, from "New" to "Won" / "Lost".

- A stage change may name the stage it started from (expected_stage): if somebody moved the
  deal meanwhile, the change answers 409 instead of overwriting it.
- WON and LOST close a deal (closed_at); moving it back to an open stage reopens it.
- update_crm: the lead's CRM status follows the deal forward only (Proposal / Negotiation ->
  "Переговори", Won -> "Клієнт"); never backwards and never for "Не контактувати".
- The weighted amount = amount × probability (the deal's own or the default of its stage);
  stage 11.6 uses it for the forecast.
"""
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models import Business, DemoSite
from app.models.crm import ActivityEntity, CrmStatus
from app.models.mixins import utcnow
from app.models.sales import Deal, DealStage, Proposal, ProposalStatus
from app.schemas.sales import DealIn, DealList, DealOut, DealUpdate, ProposalRef, StageSummary
from app.services.crm import activity
from app.services.crm.common import get_lead, live_conditions
from app.services.crm.leads import _apply_status
from app.services.sales.common import ensure_ready, local_today, text_search
from app.services.sales.money import format_money, round_half_up
from app.workers.timeutil import as_utc

DNC_MESSAGE = "Бізнес просив не контактувати: угоди й пропозиції для нього не створюються"
# Forward-only order of the CRM funnel (stage 11.3) and where a deal stage moves the lead.
FUNNEL = (CrmStatus.NEW, CrmStatus.TO_CONTACT, CrmStatus.CONTACTED, CrmStatus.INTERESTED,
          CrmStatus.NEGOTIATION, CrmStatus.CLIENT)
STAGE_CRM = {DealStage.PROPOSAL: CrmStatus.NEGOTIATION,
             DealStage.NEGOTIATION: CrmStatus.NEGOTIATION,
             DealStage.WON: CrmStatus.CLIENT}


def ensure_not_dnc(business: Business) -> None:
    if business.crm_status == CrmStatus.DO_NOT_CONTACT:
        raise ConflictError(DNC_MESSAGE, code="do_not_contact")


def crm_forward(db: Session, business_id: int, target: Optional[str], *,
                actor: str = "user") -> bool:
    """Move the lead's CRM status to `target` if that is a step forward. True = changed."""
    if not target:
        return False
    current = db.scalar(select(Business.crm_status).where(Business.id == business_id))
    if current is None or current == target or current == CrmStatus.DO_NOT_CONTACT:
        return False
    if current in FUNNEL and FUNNEL.index(target) <= FUNNEL.index(current):
        return False
    if current not in FUNNEL and current != CrmStatus.REJECTED:
        return False
    return bool(_apply_status(db, business_id, current, target, actor=actor))


def probability(deal: Deal) -> int:
    if deal.stage in DealStage.CLOSED:
        return DealStage.PROBABILITY[deal.stage]
    if deal.probability is not None:
        return deal.probability
    return DealStage.PROBABILITY.get(deal.stage, 0)


def weighted(deal: Deal) -> int:
    return round_half_up(Decimal(deal.amount_minor) * Decimal(probability(deal)) / Decimal(100))


def _proposal_refs(db: Session, deal_ids: list[int]) -> dict[int, list[ProposalRef]]:
    refs: dict[int, list[ProposalRef]] = {i: [] for i in deal_ids}
    if not deal_ids:
        return refs
    for row in db.scalars(select(Proposal).where(Proposal.deal_id.in_(deal_ids))
                          .order_by(Proposal.id.desc())):
        refs[row.deal_id].append(ProposalRef(
            id=row.id, number=row.number, status=row.status,
            status_label=ProposalStatus.LABELS.get(row.status, row.status),
            total_label=format_money(row.total_minor, row.currency)))
    return refs


def deals_out(db: Session, rows: list[Deal], *, today: Optional[date] = None) -> list[DealOut]:
    today = today or local_today()
    names = dict(db.execute(select(Business.id, Business.name).where(
        Business.id.in_({r.business_id for r in rows}))).all()) if rows else {}
    refs = _proposal_refs(db, [r.id for r in rows])
    out = []
    for row in rows:
        is_open = row.stage in DealStage.OPEN
        out.append(DealOut(
            id=row.id, business_id=row.business_id, business_name=names.get(row.business_id),
            title=row.title, stage=row.stage,
            stage_label=DealStage.LABELS.get(row.stage, row.stage),
            is_open=is_open, amount_minor=row.amount_minor,
            amount_label=format_money(row.amount_minor, row.currency), currency=row.currency,
            probability=row.probability, probability_effective=probability(row),
            weighted_minor=weighted(row), expected_close_on=row.expected_close_on,
            is_late=bool(is_open and row.expected_close_on and row.expected_close_on < today),
            demo_site_id=row.demo_site_id, note=row.note, lost_reason=row.lost_reason,
            closed_at=as_utc(row.closed_at) if row.closed_at else None,
            proposals=refs.get(row.id, []),
            created_at=as_utc(row.created_at), updated_at=as_utc(row.updated_at)))
    return out


def _summary(db: Session, conditions: list) -> list[StageSummary]:
    stages = {s: StageSummary(stage=s, label=DealStage.LABELS[s], count=0, amounts={},
                              weighted={}) for s in DealStage.ALL}
    for row in db.scalars(select(Deal).join(Business, Business.id == Deal.business_id)
                          .where(*conditions)):
        item = stages.get(row.stage)
        if item is None:
            continue
        item.count += 1
        item.amounts[row.currency] = item.amounts.get(row.currency, 0) + row.amount_minor
        item.weighted[row.currency] = item.weighted.get(row.currency, 0) + weighted(row)
    return list(stages.values())


def list_deals(db: Session, *, stage: Optional[str] = None, business_id: Optional[int] = None,
               q: Optional[str] = None, limit: int = 100, offset: int = 0) -> DealList:
    ensure_ready(db)
    conditions = list(live_conditions())
    if business_id:
        conditions.append(Deal.business_id == business_id)
    if q and q.strip():
        conditions.append(text_search(q, Deal.title, Business.name))
    summary = _summary(db, conditions)
    if stage == "OPEN":
        conditions.append(Deal.stage.in_(DealStage.OPEN))
    elif stage == "CLOSED":
        conditions.append(Deal.stage.in_(DealStage.CLOSED))
    elif stage:
        conditions.append(Deal.stage == stage)
    base = select(Deal).join(Business, Business.id == Deal.business_id).where(*conditions)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = list(db.scalars(base.order_by(Deal.updated_at.desc(), Deal.id.desc())
                           .limit(limit).offset(offset)))
    return DealList(items=deals_out(db, rows), total=total, stages=summary)


def get_row(db: Session, deal_id: int) -> Deal:
    ensure_ready(db)
    row = db.get(Deal, deal_id)
    if row is None:
        raise NotFoundError("Угоду не знайдено")
    return row


def get_deal(db: Session, deal_id: int) -> DealOut:
    return deals_out(db, [get_row(db, deal_id)])[0]


def _check_demo(db: Session, business_id: int, demo_site_id: Optional[int]) -> None:
    if demo_site_id is None:
        return
    owner = db.scalar(select(DemoSite.business_id).where(DemoSite.id == demo_site_id))
    if owner != business_id:
        raise ValidationAppError("Демо-сайт не знайдено або він для іншого бізнесу")


def default_title(business: Business) -> str:
    return f"Сайт для «{business.name}»"[:200]


def create_deal(db: Session, data: DealIn, *, commit: bool = True,
                update_crm: bool = True) -> Deal:
    ensure_ready(db)
    business = get_lead(db, data.business_id)
    ensure_not_dnc(business)
    _check_demo(db, business.id, data.demo_site_id)
    now = utcnow()
    row = Deal(business_id=business.id, title=data.title or default_title(business),
               stage=data.stage, amount_minor=data.amount_minor, currency=data.currency,
               probability=data.probability, expected_close_on=data.expected_close_on,
               demo_site_id=data.demo_site_id, note=data.note,
               closed_at=now if data.stage in DealStage.CLOSED else None)
    db.add(row)
    db.flush()
    activity.log(db, business.id, ActivityEntity.DEAL, "created", entity_id=row.id,
                 new=row.title)
    if update_crm:
        crm_forward(db, business.id, STAGE_CRM.get(row.stage))
    if commit:
        db.commit()
    return row


def move_stage(db: Session, deal: Deal, new: str, *, update_crm: bool = True,
               actor: str = "user") -> bool:
    """Conditional UPDATE: False when the deal was moved meanwhile (nothing is changed)."""
    current = deal.stage
    if current == new:
        return True
    now = utcnow()
    values = {"stage": new, "updated_at": now,
              "closed_at": now if new in DealStage.CLOSED else None}
    result = db.execute(update(Deal).where(Deal.id == deal.id, Deal.stage == current)
                        .values(values).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        return False
    db.expire(deal)
    activity.log(db, deal.business_id, ActivityEntity.DEAL, "stage", entity_id=deal.id,
                 field="stage", old=current, new=new, actor=actor)
    if update_crm:
        crm_forward(db, deal.business_id, STAGE_CRM.get(new), actor=actor)
    return True


def update_deal(db: Session, deal_id: int, data: DealUpdate) -> DealOut:
    row = get_row(db, deal_id)
    fields = data.model_fields_set
    if data.expected_stage is not None and row.stage != data.expected_stage:
        raise ConflictError(
            f"Угоду вже перемістили на етап «{DealStage.LABELS.get(row.stage, row.stage)}»: "
            "онови сторінку", code="stale_stage")
    if data.stage is not None and data.stage != row.stage:
        if data.stage in DealStage.OPEN:  # closing (won / lost) is always allowed
            business = db.get(Business, row.business_id)
            if business is not None:
                ensure_not_dnc(business)
        if not move_stage(db, row, data.stage, update_crm=data.update_crm):
            db.rollback()
            raise ConflictError("Угоду змінили одночасно: онови сторінку", code="stale_stage")
    for name in ("title", "amount_minor", "currency"):
        value = getattr(data, name)
        if name in fields and value is not None:
            setattr(row, name, value)
    for name in ("probability", "expected_close_on", "note", "lost_reason"):
        if name in fields:
            setattr(row, name, getattr(data, name))
    if "demo_site_id" in fields:
        _check_demo(db, row.business_id, data.demo_site_id)
        row.demo_site_id = data.demo_site_id
    row.updated_at = utcnow()
    db.commit()
    return get_deal(db, row.id)


def delete_deal(db: Session, deal_id: int) -> None:
    """Proposals of the deal stay (without a deal)."""
    row = get_row(db, deal_id)
    db.execute(update(Proposal).where(Proposal.deal_id == row.id).values(deal_id=None)
               .execution_options(synchronize_session=False))
    activity.log(db, row.business_id, ActivityEntity.DEAL, "deleted", entity_id=row.id,
                 old=row.title)
    db.delete(row)
    db.commit()


def open_deal(db: Session, business_id: int) -> Optional[Deal]:
    return db.scalar(select(Deal).where(Deal.business_id == business_id,
                                        Deal.stage.in_(DealStage.OPEN))
                     .order_by(Deal.updated_at.desc(), Deal.id.desc()).limit(1))


def lead_deals(db: Session, business_id: int) -> list[DealOut]:
    rows = list(db.scalars(select(Deal).where(Deal.business_id == business_id)
                           .order_by(Deal.stage.in_(DealStage.OPEN).desc(),
                                     Deal.updated_at.desc(), Deal.id.desc())))
    return deals_out(db, rows)
