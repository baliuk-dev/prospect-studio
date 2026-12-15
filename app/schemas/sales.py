"""Schemas of stage 11.5: service catalog, deals, commercial proposals.

Money is an integer number of minor units (kopecks / cents) everywhere in the API;
quantities are thousandths (1500 = 1.5), percents are basis points (1250 = 12.5 %).
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.crm import ChannelValue, ReminderOut
from app.schemas.publishing import ClientLinkOut
from app.services.demo_studio.spec import DesignKey

CurrencyValue = Literal["UAH", "USD", "EUR"]
ServiceKindValue = Literal["SERVICE", "PACKAGE", "EXTRA"]
BillingValue = Literal["ONE_TIME", "MONTHLY"]
DealStageValue = Literal["NEW", "PROPOSAL", "NEGOTIATION", "WON", "LOST"]
ProposalStatusValue = Literal["DRAFT", "SENT", "ACCEPTED", "REJECTED", "EXPIRED", "CANCELLED"]
DiscountKindValue = Literal["NONE", "PERCENT", "AMOUNT"]
TaxModeValue = Literal["NONE", "ADDED", "INCLUDED"]
ItemKindValue = Literal["SERVICE", "EXTRA"]

MAX_PRICE = 10 ** 12  # minor units per unit
MAX_QUANTITY = 10 ** 9  # thousandths
MAX_ITEMS = 100
MAX_BULK_DEMOS = 50


def _required(value: Optional[str], message: str) -> str:
    value = " ".join((value or "").split())
    if not value:
        raise ValueError(message)
    return value


def _text(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    return value or None


# ---------- catalog ----------

class ServiceIn(BaseModel):
    kind: ServiceKindValue = "SERVICE"
    name: str = Field(max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    includes: list[str] = Field(default_factory=list, max_length=30)
    unit: str = Field(default="послуга", max_length=30)
    price_minor: int = Field(default=0, ge=0, le=MAX_PRICE)
    currency: CurrencyValue = "UAH"
    billing: BillingValue = "ONE_TIME"
    category_id: Optional[int] = Field(default=None, ge=1)
    is_active: bool = True
    position: int = Field(default=0, ge=0, le=100000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _required(value, "Вкажи назву послуги")

    @field_validator("unit")
    @classmethod
    def _unit(cls, value: str) -> str:
        return " ".join((value or "").split()) or "послуга"

    @field_validator("description")
    @classmethod
    def _description(cls, value: Optional[str]) -> Optional[str]:
        return _text(value)

    @field_validator("includes")
    @classmethod
    def _includes(cls, value: list[str]) -> list[str]:
        lines = [" ".join(line.split())[:200] for line in value]
        return [line for line in lines if line]


class ServiceUpdate(BaseModel):
    kind: Optional[ServiceKindValue] = None
    name: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    includes: Optional[list[str]] = Field(default=None, max_length=30)
    unit: Optional[str] = Field(default=None, max_length=30)
    price_minor: Optional[int] = Field(default=None, ge=0, le=MAX_PRICE)
    currency: Optional[CurrencyValue] = None
    billing: Optional[BillingValue] = None
    category_id: Optional[int] = Field(default=None, ge=1)
    is_active: Optional[bool] = None
    position: Optional[int] = Field(default=None, ge=0, le=100000)

    _name = field_validator("name")(lambda cls, v: None if v is None else _required(
        v, "Вкажи назву послуги"))
    _description = field_validator("description")(lambda cls, v: _text(v))
    _includes = field_validator("includes")(lambda cls, v: None if v is None else [
        line for line in (" ".join(x.split())[:200] for x in v) if line])


class ServiceOut(BaseModel):
    id: int
    kind: str
    kind_label: str
    name: str
    description: Optional[str] = None
    includes: list[str] = []
    unit: str
    price_minor: int
    price_label: str
    currency: str
    billing: str
    billing_label: str
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    is_active: bool
    position: int
    created_at: datetime
    updated_at: datetime


# ---------- settings ----------

class SalesSettings(BaseModel):
    """app_settings "sales": works on any database version."""

    rates: dict[str, str] = Field(default_factory=lambda: {"USD": "", "EUR": ""})
    default_currency: CurrencyValue = "UAH"
    tax_mode: TaxModeValue = "NONE"
    tax_label: str = Field(default="ПДВ", max_length=40)
    tax_rate_bp: int = Field(default=2000, ge=0, le=10000)
    validity_days: int = Field(default=14, ge=1, le=365)
    intro: str = Field(default="", max_length=3000)
    terms: str = Field(default="", max_length=5000)

    @field_validator("rates")
    @classmethod
    def _rates(cls, value: dict[str, str]) -> dict[str, str]:
        out = {}
        for code in ("USD", "EUR"):
            raw = str(value.get(code) or "").strip().replace(",", ".").replace(" ", "")
            if raw:
                try:
                    number = Decimal(raw)
                except InvalidOperation:
                    raise ValueError(f"Курс {code}: число на кшталт 41.25") from None
                if not number.is_finite() or number <= 0 or number > 100000:
                    raise ValueError(f"Курс {code}: більше нуля")
                raw = format(number.normalize(), "f")
            out[code] = raw
        return out

    @field_validator("tax_label")
    @classmethod
    def _tax_label(cls, value: str) -> str:
        return " ".join((value or "").split()) or "ПДВ"


# ---------- deals ----------

class DealIn(BaseModel):
    business_id: int = Field(ge=1)
    title: Optional[str] = Field(default=None, max_length=200)
    stage: DealStageValue = "NEW"
    amount_minor: int = Field(default=0, ge=0, le=10 ** 15)
    currency: CurrencyValue = "UAH"
    probability: Optional[int] = Field(default=None, ge=0, le=100)
    expected_close_on: Optional[date] = None
    demo_site_id: Optional[int] = Field(default=None, ge=1)
    note: Optional[str] = Field(default=None, max_length=5000)

    _title = field_validator("title")(lambda cls, v: _text(v))
    _note = field_validator("note")(lambda cls, v: _text(v))


class DealUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    stage: Optional[DealStageValue] = None
    expected_stage: Optional[DealStageValue] = None
    amount_minor: Optional[int] = Field(default=None, ge=0, le=10 ** 15)
    currency: Optional[CurrencyValue] = None
    probability: Optional[int] = Field(default=None, ge=0, le=100)
    expected_close_on: Optional[date] = None
    demo_site_id: Optional[int] = Field(default=None, ge=1)
    note: Optional[str] = Field(default=None, max_length=5000)
    lost_reason: Optional[str] = Field(default=None, max_length=500)
    # Move the lead's CRM status forward with the stage (WON -> CLIENT, NEGOTIATION ->
    # NEGOTIATION); never backwards, never for "do not contact".
    update_crm: bool = True

    _title = field_validator("title")(lambda cls, v: None if v is None else _required(
        v, "Вкажи назву угоди"))
    _note = field_validator("note", "lost_reason")(lambda cls, v: _text(v))


class ProposalRef(BaseModel):
    id: int
    number: str
    status: str
    status_label: str
    total_label: str


class DealOut(BaseModel):
    id: int
    business_id: int
    business_name: Optional[str] = None
    title: str
    stage: str
    stage_label: str
    is_open: bool
    amount_minor: int
    amount_label: str
    currency: str
    probability: Optional[int] = None
    probability_effective: int
    weighted_minor: int
    expected_close_on: Optional[date] = None
    is_late: bool = False
    demo_site_id: Optional[int] = None
    note: Optional[str] = None
    lost_reason: Optional[str] = None
    closed_at: Optional[datetime] = None
    proposals: list[ProposalRef] = []
    created_at: datetime
    updated_at: datetime


class StageSummary(BaseModel):
    stage: str
    label: str
    count: int
    amounts: dict[str, int]
    weighted: dict[str, int]


class DealList(BaseModel):
    items: list[DealOut]
    total: int
    stages: list[StageSummary]


# ---------- proposals ----------

class ItemIn(BaseModel):
    kind: ItemKindValue = "SERVICE"
    service_id: Optional[int] = Field(default=None, ge=1)
    name: str = Field(max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    unit: str = Field(default="послуга", max_length=30)
    quantity_milli: int = Field(default=1000, ge=1, le=MAX_QUANTITY)
    unit_price_minor: int = Field(default=0, ge=0, le=MAX_PRICE)
    discount_bp: int = Field(default=0, ge=0, le=10000)
    billing: BillingValue = "ONE_TIME"

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _required(value, "Вкажи назву позиції")

    @field_validator("unit")
    @classmethod
    def _unit(cls, value: str) -> str:
        return " ".join((value or "").split()) or "послуга"

    @field_validator("description")
    @classmethod
    def _description(cls, value: Optional[str]) -> Optional[str]:
        return _text(value)


class ProposalCreate(BaseModel):
    business_id: int = Field(ge=1)
    title: Optional[str] = Field(default=None, max_length=200)
    currency: Optional[CurrencyValue] = None
    deal_id: Optional[int] = Field(default=None, ge=1)
    # No deal given: use the lead's open deal or create one (stage "Proposal").
    create_deal: bool = True
    demo_site_id: Optional[int] = Field(default=None, ge=1)
    service_ids: list[int] = Field(default_factory=list, max_length=MAX_ITEMS)
    items: list[ItemIn] = Field(default_factory=list, max_length=MAX_ITEMS)

    _title = field_validator("title")(lambda cls, v: _text(v))


class ProposalUpdate(BaseModel):
    revision: int = Field(ge=1)
    title: Optional[str] = Field(default=None, max_length=200)
    currency: Optional[CurrencyValue] = None
    issued_on: Optional[date] = None
    valid_until: Optional[date] = None
    intro: Optional[str] = Field(default=None, max_length=3000)
    terms: Optional[str] = Field(default=None, max_length=5000)
    discount_kind: Optional[DiscountKindValue] = None
    discount_value: Optional[int] = Field(default=None, ge=0, le=10 ** 15)
    tax_mode: Optional[TaxModeValue] = None
    tax_label: Optional[str] = Field(default=None, max_length=40)
    tax_rate_bp: Optional[int] = Field(default=None, ge=0, le=10000)
    demo_site_id: Optional[int] = Field(default=None, ge=0)  # 0 = no demo
    deal_id: Optional[int] = Field(default=None, ge=0)  # 0 = no deal
    items: Optional[list[ItemIn]] = Field(default=None, max_length=MAX_ITEMS)

    _title = field_validator("title")(lambda cls, v: None if v is None else _required(
        v, "Вкажи назву пропозиції"))


class ProposalConvertIn(BaseModel):
    revision: int = Field(ge=1)
    currency: CurrencyValue


class ProposalStatusIn(BaseModel):
    status: ProposalStatusValue
    expected_status: Optional[ProposalStatusValue] = None
    note: Optional[str] = Field(default=None, max_length=500)
    update_crm: bool = True
    # Stage 12.4, only for SENT (ignored otherwise): write the sending to the CRM history
    # and plan a reminder in 3 / 7 days (none if the lead has an open one within 7 days).
    record_interaction: bool = False
    follow_up_days: Optional[Literal[3, 7]] = None
    channel: Optional[ChannelValue] = None
    tz_offset: Optional[int] = Field(default=None, ge=-14 * 60, le=14 * 60)

    _note = field_validator("note")(lambda cls, v: _text(v))


class ItemOut(BaseModel):
    id: int
    position: int
    kind: str
    service_id: Optional[int] = None
    name: str
    description: Optional[str] = None
    unit: str
    quantity_milli: int
    quantity_label: str
    unit_price_minor: int
    unit_price_label: str
    discount_bp: int
    discount_label: Optional[str] = None
    billing: str
    billing_label: str
    line_total_minor: int
    line_total_label: str


class TotalsOut(BaseModel):
    subtotal_minor: int
    discount_minor: int
    extras_minor: int
    tax_minor: int
    total_minor: int
    monthly_minor: int
    monthly_tax_minor: int
    monthly_total_minor: int
    labels: dict[str, str]
    total_in_words: Optional[str] = None


class HistoryOut(BaseModel):
    id: int
    from_status: Optional[str] = None
    from_label: Optional[str] = None
    to_status: str
    to_label: str
    note: Optional[str] = None
    actor: str
    created_at: datetime


class Choice(BaseModel):
    key: str
    label: str


class ProposalLead(BaseModel):
    id: int
    name: str
    city_name: Optional[str] = None
    address: Optional[str] = None
    crm_status: str
    category_name: Optional[str] = None


class ProposalDemo(BaseModel):
    id: int
    title: str
    # The link for the client (stage 12.1: the published page first; never a link that
    # opens only on this computer). The name stays for compatibility.
    share_url: Optional[str] = None
    link: Optional[ClientLinkOut] = None


class ProposalFollowUp(BaseModel):
    interaction_id: Optional[int] = None
    reminder: Optional[ReminderOut] = None
    reminder_existing: bool = False


class ProposalOut(BaseModel):
    id: int
    number: str
    title: str
    status: str
    status_label: str
    editable: bool
    is_overdue: bool
    transitions: list[Choice]
    business: ProposalLead
    deal: Optional[DealOut] = None
    demo: Optional[ProposalDemo] = None
    currency: str
    issued_on: date
    valid_until: Optional[date] = None
    intro: Optional[str] = None
    terms: Optional[str] = None
    discount_kind: str
    discount_value: int
    tax_mode: str
    tax_label: str
    tax_rate_bp: int
    items: list[ItemOut]
    totals: TotalsOut
    history: list[HistoryOut]
    revision: int
    sent_at: Optional[datetime] = None
    decided_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    # Stage 12.4: only in the answer of «Позначити надісланою» with the follow-up.
    follow_up: Optional[ProposalFollowUp] = None


class ProposalRow(BaseModel):
    id: int
    number: str
    title: str
    business_id: int
    business_name: Optional[str] = None
    status: str
    status_label: str
    currency: str
    total_minor: int
    total_label: str
    monthly_label: Optional[str] = None
    issued_on: date
    valid_until: Optional[date] = None
    is_overdue: bool = False
    updated_at: datetime


class ProposalList(BaseModel):
    items: list[ProposalRow]
    total: int
    counts: dict[str, int]


class LeadSales(BaseModel):
    business_id: int
    deals: list[DealOut]
    proposals: list[ProposalRow]
    blocked_reason: Optional[str] = None


# ---------- bulk demos ----------

class BulkDemoIn(BaseModel):
    business_ids: list[int] = Field(min_length=1, max_length=MAX_BULK_DEMOS)
    design: DesignKey = "apple_glass"
    skip_existing: bool = True


class BulkDemoOut(BaseModel):
    created: int
    demo_ids: list[int] = []
    skipped_existing: int = 0
    skipped_dnc: int = 0
    skipped_missing: int = 0
    failed: int = 0
    errors: list[str] = []
