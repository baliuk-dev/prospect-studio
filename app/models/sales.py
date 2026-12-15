"""Services, deals and commercial proposals (stage 11.5).

- service_catalog: what the person sells — single services and packages (a package lists
  what it includes), a price in minor units (kopecks / cents) of one currency, one-time or
  monthly.
- deals: a sale to one lead (stage NEW -> PROPOSAL -> NEGOTIATION -> WON / LOST, amount,
  probability, expected close date); proposals and the forecast of 11.6 use it.
- proposals + proposal_items: a commercial proposal with a unique number КП-YYYY-NNNN,
  lines with quantity, price and discount, extra costs, a discount on the whole, a tax,
  totals stored at every save; proposal_status_history keeps every status change.

Money is always an integer number of minor units: no floats anywhere (see
app/services/sales/money.py for the rounding rules).
"""
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class Currency:
    UAH = "UAH"
    USD = "USD"
    EUR = "EUR"
    ALL = (UAH, USD, EUR)
    DEFAULT = UAH
    SYMBOLS = {UAH: "₴", USD: "$", EUR: "€"}
    LABELS = {UAH: "Гривня (₴)", USD: "Долар США ($)", EUR: "Євро (€)"}


class ServiceKind:
    SERVICE = "SERVICE"
    PACKAGE = "PACKAGE"
    EXTRA = "EXTRA"  # domain, hosting, ...: becomes an "additional cost" line (not discounted)
    ALL = (SERVICE, PACKAGE, EXTRA)
    LABELS = {SERVICE: "Послуга", PACKAGE: "Пакет", EXTRA: "Додаткові витрати"}


class Billing:
    ONE_TIME = "ONE_TIME"
    MONTHLY = "MONTHLY"
    ALL = (ONE_TIME, MONTHLY)
    LABELS = {ONE_TIME: "разово", MONTHLY: "щомісяця"}


class DealStage:
    NEW = "NEW"
    PROPOSAL = "PROPOSAL"
    NEGOTIATION = "NEGOTIATION"
    WON = "WON"
    LOST = "LOST"
    ALL = (NEW, PROPOSAL, NEGOTIATION, WON, LOST)
    OPEN = (NEW, PROPOSAL, NEGOTIATION)
    CLOSED = (WON, LOST)
    LABELS = {NEW: "Нова", PROPOSAL: "Пропозиція", NEGOTIATION: "Переговори",
              WON: "Виграна", LOST: "Програна"}
    # The default chance of winning per stage (the deal may override it).
    PROBABILITY = {NEW: 10, PROPOSAL: 40, NEGOTIATION: 60, WON: 100, LOST: 0}


class ProposalStatus:
    DRAFT = "DRAFT"
    SENT = "SENT"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    ALL = (DRAFT, SENT, ACCEPTED, REJECTED, EXPIRED, CANCELLED)
    LABELS = {DRAFT: "Чернетка", SENT: "Надіслана", ACCEPTED: "Прийнята",
              REJECTED: "Відхилена", EXPIRED: "Прострочена", CANCELLED: "Скасована"}
    # Allowed changes; anything else answers 409.
    TRANSITIONS = {
        DRAFT: (SENT, CANCELLED),
        SENT: (ACCEPTED, REJECTED, EXPIRED, DRAFT, CANCELLED),
        ACCEPTED: (CANCELLED,),
        REJECTED: (DRAFT,),
        EXPIRED: (DRAFT, SENT),
        CANCELLED: (DRAFT,),
    }
    EDITABLE = (DRAFT,)
    OPEN = (DRAFT, SENT)


class DiscountKind:
    NONE = "NONE"
    PERCENT = "PERCENT"
    AMOUNT = "AMOUNT"
    ALL = (NONE, PERCENT, AMOUNT)


class TaxMode:
    NONE = "NONE"
    ADDED = "ADDED"  # the tax is added on top of the prices
    INCLUDED = "INCLUDED"  # the prices already include the tax ("у т. ч. ПДВ")
    ALL = (NONE, ADDED, INCLUDED)
    LABELS = {NONE: "Без податку", ADDED: "Додати до суми", INCLUDED: "Уже в цінах"}


class ItemKind:
    SERVICE = "SERVICE"
    EXTRA = "EXTRA"  # an additional cost (domain, hosting, ...): not discounted
    ALL = (SERVICE, EXTRA)
    LABELS = {SERVICE: "Послуга", EXTRA: "Додаткові витрати"}


class ServiceItem(TimestampMixin, Base):
    __tablename__ = "service_catalog"
    __table_args__ = (Index("ix_service_catalog_active_position", "is_active", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default=ServiceKind.SERVICE)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    includes: Mapped[Any] = mapped_column(JSON, nullable=True)  # list of lines (packages)
    unit: Mapped[str] = mapped_column(String(30), default="послуга")
    price_minor: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(3), default=Currency.DEFAULT)
    billing: Mapped[str] = mapped_column(String(20), default=Billing.ONE_TIME)
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Deal(TimestampMixin, Base):
    __tablename__ = "deals"
    __table_args__ = (
        Index("ix_deals_business_id", "business_id"),
        Index("ix_deals_stage", "stage"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    stage: Mapped[str] = mapped_column(String(20), default=DealStage.NEW)
    amount_minor: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(3), default=Currency.DEFAULT)
    probability: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    expected_close_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    demo_site_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("demo_sites.id", ondelete="SET NULL"), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    lost_reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                          nullable=True)


class Proposal(TimestampMixin, Base):
    __tablename__ = "proposals"
    __table_args__ = (
        UniqueConstraint("number", name="uq_proposals_number"),
        UniqueConstraint("year", "seq", name="uq_proposals_year_seq"),
        Index("ix_proposals_business_id", "business_id"),
        Index("ix_proposals_status", "status"),
        Index("ix_proposals_deal_id", "deal_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(20))
    year: Mapped[int] = mapped_column(Integer)
    seq: Mapped[int] = mapped_column(Integer)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    deal_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("deals.id", ondelete="SET NULL"), nullable=True)
    demo_site_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("demo_sites.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default=ProposalStatus.DRAFT)
    currency: Mapped[str] = mapped_column(String(3), default=Currency.DEFAULT)
    issued_on: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    intro: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    terms: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    discount_kind: Mapped[str] = mapped_column(String(10), default=DiscountKind.NONE)
    # PERCENT: basis points (1250 = 12.5 %); AMOUNT: minor units.
    discount_value: Mapped[int] = mapped_column(Integer, default=0)
    tax_mode: Mapped[str] = mapped_column(String(10), default=TaxMode.NONE)
    tax_label: Mapped[str] = mapped_column(String(40), default="ПДВ")
    tax_rate_bp: Mapped[int] = mapped_column(Integer, default=0)
    # Totals at the last save (minor units): one-time block and the monthly block.
    subtotal_minor: Mapped[int] = mapped_column(Integer, default=0)
    discount_minor: Mapped[int] = mapped_column(Integer, default=0)
    extras_minor: Mapped[int] = mapped_column(Integer, default=0)
    tax_minor: Mapped[int] = mapped_column(Integer, default=0)
    total_minor: Mapped[int] = mapped_column(Integer, default=0)
    monthly_minor: Mapped[int] = mapped_column(Integer, default=0)
    monthly_tax_minor: Mapped[int] = mapped_column(Integer, default=0)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                           nullable=True)


class ProposalItem(Base):
    __tablename__ = "proposal_items"
    __table_args__ = (Index("ix_proposal_items_proposal_id", "proposal_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(10), default=ItemKind.SERVICE)
    service_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("service_catalog.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    unit: Mapped[str] = mapped_column(String(30), default="послуга")
    quantity_milli: Mapped[int] = mapped_column(Integer, default=1000)  # 1000 = 1
    unit_price_minor: Mapped[int] = mapped_column(Integer, default=0)
    discount_bp: Mapped[int] = mapped_column(Integer, default=0)
    billing: Mapped[str] = mapped_column(String(20), default=Billing.ONE_TIME)
    line_total_minor: Mapped[int] = mapped_column(Integer, default=0)


class ProposalStatusHistory(Base):
    __tablename__ = "proposal_status_history"
    __table_args__ = (Index("ix_proposal_status_history_proposal_id", "proposal_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id", ondelete="CASCADE"))
    from_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20))
    note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    actor: Mapped[str] = mapped_column(String(20), default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
