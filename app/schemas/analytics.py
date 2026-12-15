"""Sales analytics (stage 11.6): the funnel, channels, the forecast and monthly goals."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.reports import AppliedFilter, PeriodOut

MAX_GOAL = 1_000_000
MAX_REVENUE = 10 ** 12  # whole units of the default currency


class FunnelStep(BaseModel):
    key: str
    label: str
    hint: str
    count: int
    share: Optional[float] = None       # of the leads found in the period
    conversion: Optional[float] = None  # of the previous step


class ChannelRow(BaseModel):
    key: str
    label: str
    interactions: int
    outbound: int
    inbound: int
    leads: int
    replied_leads: int
    positive: int
    response_rate: Optional[float] = None


class OutcomeRow(BaseModel):
    key: str
    label: str
    count: int


class Money(BaseModel):
    """Amounts in minor units of `currency`; `other` keeps amounts that could not be
    converted (no exchange rate in the sales settings), per currency."""

    currency: str
    amount_minor: int = 0
    other: dict[str, int] = Field(default_factory=dict)


class ForecastMonth(BaseModel):
    key: str            # "YYYY-MM", "overdue", "later" or "none"
    label: str
    deals: int
    amount: Money
    weighted: Money


class WonMonth(BaseModel):
    key: str
    label: str
    deals: int
    amount: Money


class Forecast(BaseModel):
    currency: str
    missing_rates: list[str]
    open_deals: int
    open_amount: Money
    open_weighted: Money
    months: list[ForecastMonth]
    won_months: list[WonMonth]
    won: int                       # in the period
    lost: int
    win_rate: Optional[float] = None
    won_amount: Money
    average_won: Optional[Money] = None
    average_cycle_days: Optional[float] = None


class GoalProgress(BaseModel):
    key: str
    label: str
    unit: str
    target: Optional[int] = None
    actual: int
    share: Optional[float] = None
    expected: Optional[float] = None  # where the pace should be today (target * days share)
    other: dict[str, int] = Field(default_factory=dict)  # revenue: unconverted currencies


class GoalsOut(BaseModel):
    month: str          # "YYYY-MM" (local)
    label: str
    days_passed: int
    days_total: int
    currency: str
    items: list[GoalProgress]


class AnalyticsOut(BaseModel):
    generated_at: datetime
    period: PeriodOut
    filters: list[AppliedFilter]
    funnel: list[FunnelStep]
    channels: list[ChannelRow]
    outcomes: list[OutcomeRow]
    forecast: Forecast
    goals: GoalsOut
    notes: list[str]


class GoalSettings(BaseModel):
    """app_settings "goals": monthly targets; empty = no goal. Works on any database."""

    contacts: Optional[int] = Field(default=None, ge=0, le=MAX_GOAL)
    demos: Optional[int] = Field(default=None, ge=0, le=MAX_GOAL)
    proposals: Optional[int] = Field(default=None, ge=0, le=MAX_GOAL)
    clients: Optional[int] = Field(default=None, ge=0, le=MAX_GOAL)
    revenue: Optional[int] = Field(default=None, ge=0, le=MAX_REVENUE)
