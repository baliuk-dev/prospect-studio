"""Schemas of stage 11.4: sequences of touches, enrollments, notifications and "My day"."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.crm import AgendaLead, ChannelValue, CrmStatusValue

EnrollmentStatusValue = Literal["ACTIVE", "PAUSED", "COMPLETED", "STOPPED"]
MAX_STEPS = 20
MAX_BULK = 5000


def _required(value: Optional[str], message: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValueError(message)
    return value


def _optional(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    return value or None


# ---------- sequences ----------

class StepIn(BaseModel):
    delay_days: int = Field(default=0, ge=0, le=365)
    channel: ChannelValue
    template_id: Optional[int] = None
    title: str = Field(max_length=200)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        return _required(value, "Опиши, що зробити на цьому кроці")


class StepOut(BaseModel):
    id: int
    position: int
    delay_days: int
    channel: str
    channel_label: str
    template_id: Optional[int] = None
    template_name: Optional[str] = None
    title: str


class SequenceIn(BaseModel):
    name: str = Field(max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    category_id: Optional[int] = None
    is_active: bool = True
    stop_on_reply: bool = True
    stop_statuses: list[CrmStatusValue] = Field(
        default_factory=lambda: ["INTERESTED", "NEGOTIATION", "CLIENT", "REJECTED"])
    steps: list[StepIn] = Field(min_length=1, max_length=MAX_STEPS)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _required(value, "Вкажи назву послідовності")

    @field_validator("description")
    @classmethod
    def _description(cls, value: Optional[str]) -> Optional[str]:
        return _optional(value)


class SequenceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    category_id: Optional[int] = None
    is_active: Optional[bool] = None
    stop_on_reply: Optional[bool] = None
    stop_statuses: Optional[list[CrmStatusValue]] = None
    # The whole list (replaces the steps); open enrollments keep their step number.
    steps: Optional[list[StepIn]] = Field(default=None, min_length=1, max_length=MAX_STEPS)

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _required(value, "Вкажи назву послідовності")

    @field_validator("description")
    @classmethod
    def _description(cls, value: Optional[str]) -> Optional[str]:
        return _optional(value)


class SequenceStats(BaseModel):
    active: int = 0
    paused: int = 0
    completed: int = 0
    stopped: int = 0
    replied: int = 0
    due: int = 0


class SequenceOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    is_active: bool
    stop_on_reply: bool
    stop_statuses: list[str]
    steps: list[StepOut]
    total_days: int
    stats: SequenceStats
    created_at: datetime
    updated_at: datetime


# ---------- enrollments ----------

class EnrollIn(BaseModel):
    business_ids: list[int] = Field(min_length=1, max_length=MAX_BULK)


class EnrollResult(BaseModel):
    enrolled: int
    skipped_open: int = 0
    skipped_dnc: int = 0
    skipped_status: int = 0
    skipped_missing: int = 0
    enrollment_ids: list[int] = []


class StepAction(BaseModel):
    """expected_step protects from doing the same step twice (two tabs, double click)."""

    expected_step: Optional[int] = Field(default=None, ge=0)


class PostponeIn(BaseModel):
    days: int = Field(default=1, ge=1, le=30)


class EnrollmentOut(BaseModel):
    id: int
    sequence_id: int
    sequence_name: str
    business_id: int
    business_name: Optional[str] = None
    status: str
    status_label: str
    step_index: int
    steps_total: int
    steps_done: int
    next_step: Optional[StepOut] = None
    next_due_at: Optional[datetime] = None
    is_due: bool = False
    started_at: datetime
    paused_at: Optional[datetime] = None
    last_done_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    stop_reason: Optional[str] = None
    stop_reason_label: Optional[str] = None


class EnrollmentList(BaseModel):
    items: list[EnrollmentOut]
    total: int


class SequenceChoice(BaseModel):
    id: int
    name: str
    steps: int
    category_id: Optional[int] = None


class LeadSequenceState(BaseModel):
    business_id: int
    current: Optional[EnrollmentOut] = None
    history: list[EnrollmentOut] = []
    sequences: list[SequenceChoice] = []
    can_enroll: bool = True
    blocked_reason: Optional[str] = None


# ---------- notifications ----------

class NotificationOut(BaseModel):
    id: int
    kind: str
    kind_label: str
    title: str
    body: Optional[str] = None
    url: Optional[str] = None
    business_id: Optional[int] = None
    created_at: datetime
    read_at: Optional[datetime] = None


class NotificationFeed(BaseModel):
    items: list[NotificationOut]
    unread: int
    latest_id: int
    poll_seconds: int


class MarkRead(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=500)
    all: bool = False


# ---------- my day ----------

class TodayItem(BaseModel):
    """A reminder or a due sequence step of one lead."""

    type: Literal["reminder", "step"]
    id: int  # reminder id or enrollment id
    due_at: Optional[datetime] = None
    overdue: bool
    title: str
    detail: Optional[str] = None
    lead: AgendaLead
    channel: Optional[str] = None
    channel_label: Optional[str] = None
    template_id: Optional[int] = None
    sequence_id: Optional[int] = None
    sequence_name: Optional[str] = None
    step_index: Optional[int] = None
    steps_total: Optional[int] = None


class TodayLead(BaseModel):
    lead: AgendaLead
    score: Optional[int] = None
    tier: Optional[str] = None
    reason: Optional[str] = None
    at: Optional[datetime] = None


class TodayCounts(BaseModel):
    # Stage 12.1: real totals (the lists below show at most overdue_limit / today_limit).
    overdue: int = 0
    today: int = 0
    steps: int = 0
    reminders: int = 0
    hot: int = 0
    replies: int = 0
    touches_today: int = 0
    done_today: int = 0


class TodayOut(BaseModel):
    date: str
    counts: TodayCounts
    overdue: list[TodayItem]
    today: list[TodayItem]
    replies: list[TodayLead]
    hot: list[TodayLead]
    limit: int
    overdue_limit: int = 100
    today_limit: int = 100
    stage11: bool = True
