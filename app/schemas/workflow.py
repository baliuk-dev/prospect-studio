"""Stage 12.4 (2.2.0): the sales workflow of a lead — progress, phone matches, the
follow-up of a sent proposal."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.crm import InteractionOut, ReminderOut

StepKey = Literal["found", "site_checked", "contacted", "demo_created", "demo_sent", "proposal",
                  "deal_closed"]
StepState = Literal["done", "probable", "not_confirmed", "lost"]


class ProgressStep(BaseModel):
    key: StepKey
    label: str
    state: StepState
    state_label: str
    # What in the stored data shows the state (None: nothing to show).
    evidence: Optional[str] = None
    at: Optional[datetime] = None
    current: bool = False


class NextAction(BaseModel):
    """The recommended next step and the button that leads there.

    action: verify | connect | send_demo | create_demo | publish_demo | proposal_new |
    proposal_open | log_result | plan | reminders | none. href is set for a page, the
    other actions are handled by the card itself (nothing is done without a click)."""

    action: str
    label: str
    reason: str
    button: Optional[str] = None
    href: Optional[str] = None
    intent: Optional[str] = None
    demo_id: Optional[int] = None
    proposal_id: Optional[int] = None


class SalesProgressOut(BaseModel):
    business_id: int
    crm_status: str
    crm_status_label: str
    steps: list[ProgressStep]
    current: Optional[StepKey] = None
    done: int = 0
    # won: the deal is closed; lost: a refusal; dnc: «Не контактувати».
    closed: Optional[Literal["won", "lost", "dnc"]] = None
    next_action: Optional[NextAction] = None


class PhoneMatchLead(BaseModel):
    id: int
    name: str
    city_name: Optional[str] = None
    address: Optional[str] = None
    category_name: Optional[str] = None
    crm_status: str
    crm_status_label: str
    website_status: Optional[str] = None
    created_at: Optional[datetime] = None


class PhoneMatch(BaseModel):
    lead: PhoneMatchLead
    phones: list[str]
    # The existing duplicate pair of the two records (Lead Finder → «Можливі дублікати»).
    candidate_id: Optional[int] = None
    candidate_status: Optional[str] = None


class PhoneMatchesOut(BaseModel):
    business_id: int
    phones: list[str]
    matches: list[PhoneMatch]
    total: int
    truncated: bool = False


class PhoneMergeIn(BaseModel):
    keep_id: int = Field(ge=1)


class PhoneMergeOut(BaseModel):
    kept_business_id: int
    merged_business_id: int
    candidate_id: int


class PhoneDifferentOut(BaseModel):
    candidate_id: int
    candidate_status: str


class SendPreviewOut(BaseModel):
    """What «Позначити надісланою» will do (read only)."""

    proposal_id: int
    number: str
    status: str
    can_send: bool
    blocked_reason: Optional[str] = None
    # An open reminder of this lead within FOLLOW_UP_WINDOW_DAYS: no second one is planned.
    existing_reminder: Optional[ReminderOut] = None
    follow_up_options: list[int]
    default_follow_up: Optional[int] = None
    window_days: int
    channels: list[str] = Field(default_factory=list)


class SentFollowUpOut(BaseModel):
    interaction: Optional[InteractionOut] = None
    reminder: Optional[ReminderOut] = None
    # True: an open reminder already existed, it is shown instead of a new one.
    reminder_existing: bool = False
