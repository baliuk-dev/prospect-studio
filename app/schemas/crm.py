"""Pydantic schemas for the CRM (stage 7). Logic lives in app/services/crm."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.scoring import ScoreOut
from app.schemas.verification import MAX_BATCH_BUSINESSES, VerificationBusinessOut, clean_http_url

CrmStatusValue = Literal[
    "NEW", "TO_CONTACT", "CONTACTED", "INTERESTED", "NEGOTIATION", "CLIENT", "REJECTED",
    "DO_NOT_CONTACT",
]
PriorityValue = Literal["LOW", "MEDIUM", "HIGH", "URGENT"]
InteractionKindValue = Literal[
    "CALL", "MESSAGE", "CLIENT_REPLY", "AGREEMENT", "MEETING", "NEGOTIATION_RESULT", "NOTE",
]
# Stage 11.3: how the contact happened (app/models/communications.py).
ChannelValue = Literal[
    "PHONE", "SMS", "VIBER", "TELEGRAM", "WHATSAPP", "INSTAGRAM", "FACEBOOK", "EMAIL",
    "IN_PERSON", "OTHER",
]
DirectionValue = Literal["OUTBOUND", "INBOUND"]
OutcomeValue = Literal[
    "NO_ANSWER", "CALLBACK", "SENT", "REPLIED", "INTERESTED", "NOT_INTERESTED", "MEETING",
    "WRONG_CONTACT", "DO_NOT_CONTACT",
]
ContactTypeValue = Literal[
    "PHONE", "EMAIL", "INSTAGRAM", "FACEBOOK", "TELEGRAM", "TIKTOK", "OTHER",
]
# These Literal types must stay in sync with the model constants
# (checked by tests/test_crm_schemas.py).

MAX_TEXT = 5000


def _strip_required(value: str, message: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValueError(message)
    return text


def _strip_optional(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip()
    return text or None


def _unique_ids(values: list[int]) -> list[int]:
    if any(value < 1 for value in values):
        raise ValueError("Ідентифікатори мають бути додатними")
    return list(dict.fromkeys(values))


TagColorValue = Literal["gray", "blue", "green", "yellow", "orange", "red", "purple", "pink",
                        "teal"]
TAG_NAME_MAX = 40
VIEW_NAME_MAX = 60
VIEW_QUERY_MAX = 2000


# ---------- output ----------

class TagOut(BaseModel):
    """A tag on a lead (stage 11.1)."""

    id: int
    name: str
    color: str = "gray"


class TagInfo(TagOut):
    """A tag in the tag list: how many live leads have it."""

    leads: int = 0
    created_at: Optional[datetime] = None


class SavedViewOut(BaseModel):
    id: int
    name: str
    query: str
    position: int = 0
    pinned: bool = True
    # Live leads matching the view now (only when asked: ?counts=true).
    count: Optional[int] = None


class QuickLead(BaseModel):
    id: int
    name: str
    city_name: Optional[str] = None
    category_name: Optional[str] = None
    crm_status: str
    score: Optional[int] = None
    score_tier: Optional[str] = None


class QuickSearchResult(BaseModel):
    """Ctrl+K: leads by name / phone / e-mail, saved views and tags by name."""

    leads: list[QuickLead] = Field(default_factory=list)
    views: list[SavedViewOut] = Field(default_factory=list)
    tags: list[TagInfo] = Field(default_factory=list)
    ready: bool = True


class CountItem(BaseModel):
    key: str
    label: str
    count: int


class ContactOut(BaseModel):
    """A live contact of a lead. editable = added by a person (only those change value)."""

    id: int
    type: str
    value: str
    value_raw: str
    source: str
    source_url: Optional[str] = None
    obtained_at: Optional[datetime] = None
    is_primary: bool
    verified: bool = False
    verified_at: Optional[datetime] = None
    editable: bool = False


class ReminderOut(BaseModel):
    id: int
    business_id: int
    due_at: datetime
    text: str
    is_done: bool
    done_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    # Open and its time has passed (computed when the response is built).
    overdue: bool = False


class InteractionOut(BaseModel):
    id: int
    business_id: int
    kind: str
    text: str
    occurred_at: datetime
    created_at: datetime
    updated_at: datetime
    # Stage 11.3 (None for older records, when not specified or before migration 0010).
    channel: Optional[str] = None
    direction: Optional[str] = None
    outcome: Optional[str] = None


class ActivityOut(BaseModel):
    id: int
    business_id: Optional[int] = None
    business_name: Optional[str] = None
    entity_type: str
    entity_id: Optional[int] = None
    action: str
    field: Optional[str] = None
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    actor: str
    created_at: datetime
    # Human-readable line built from the stored values.
    summary: str


class SourceOut(BaseModel):
    source: str
    source_id: str
    source_url: Optional[str] = None
    fetched_at: Optional[datetime] = None


class LeadRow(BaseModel):
    """A row of the lead list. Website fields are the business's current status."""

    id: int
    name: str
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    city_name: Optional[str] = None
    address: Optional[str] = None
    crm_status: str
    priority: str
    website_url: Optional[str] = None
    website_status: Optional[str] = None
    website_confidence: Optional[float] = None
    status_is_manual: bool = False
    main_contact: Optional[ContactOut] = None
    contacts_count: int = 0
    last_interaction_at: Optional[datetime] = None
    last_interaction_kind: Optional[str] = None
    next_action: Optional[ReminderOut] = None
    open_reminders: int = 0
    created_at: datetime
    updated_at: datetime
    # Stage 11.1. score: None = not calculated yet (or the database is not upgraded).
    score: Optional[int] = None
    score_tier: Optional[str] = None
    tags: list[TagOut] = Field(default_factory=list)


class LeadList(BaseModel):
    items: list[LeadRow]
    total: int
    limit: int
    offset: int
    # Leads per CRM status for the same filters (without the status filter itself).
    status_counts: dict[str, int] = Field(default_factory=dict)


class LeadIdsResponse(BaseModel):
    ids: list[int]
    total: int
    truncated: bool


class LeadDetail(LeadRow):
    region_name: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    sources: list[SourceOut] = Field(default_factory=list)
    contacts: list[ContactOut] = Field(default_factory=list)
    # Current website status and the latest check (stage 6 data, read-only here).
    website: Optional[VerificationBusinessOut] = None
    interactions: list[InteractionOut] = Field(default_factory=list)
    reminders: list[ReminderOut] = Field(default_factory=list)
    previous_status: Optional[str] = None
    status_changed_at: Optional[datetime] = None
    status_history: list[ActivityOut] = Field(default_factory=list)
    activity: list[ActivityOut] = Field(default_factory=list)
    # Stage 11.1: the score with its explanation (None before migration 0008).
    score_detail: Optional[ScoreOut] = None


class BulkResult(BaseModel):
    requested: int
    updated: int = 0
    unchanged: int = 0
    # DO_NOT_CONTACT leads are never changed by bulk actions.
    skipped_dnc: int = 0
    not_found: int = 0


class BulkReminderResult(BulkResult):
    # Stage 12.1: the same open reminder is already planned for that local day (the other
    # bulk actions keep the 1.x answer shape).
    skipped_duplicate: int = 0


class AgendaLead(BaseModel):
    id: int
    name: str
    city_name: Optional[str] = None
    crm_status: str
    priority: str
    main_contact: Optional[ContactOut] = None


class AgendaItem(ReminderOut):
    lead: AgendaLead


class AgendaResponse(BaseModel):
    scope: str
    items: list[AgendaItem]
    total: int
    limit: int
    offset: int
    counts: dict[str, int]


class CrmSummary(BaseModel):
    """CRM numbers for the dashboard. Leads = live businesses (not merged)."""

    total: int
    new: int
    in_work: int
    interested: int
    clients: int
    rejected: int
    do_not_contact: int
    statuses: list[CountItem]
    priorities: list[CountItem]
    overdue_reminders: int
    today_reminders: int
    upcoming_reminders: int
    recent_activity: list[ActivityOut]


# ---------- input ----------

class LeadCreate(BaseModel):
    """A business added by hand. Only name is required."""

    name: str = Field(max_length=255)
    category_id: Optional[int] = Field(default=None, ge=1)
    city_name: Optional[str] = Field(default=None, max_length=255)
    region_name: Optional[str] = Field(default=None, max_length=255)
    address: Optional[str] = Field(default=None, max_length=500)
    phone: Optional[str] = Field(default=None, max_length=100)
    email: Optional[str] = Field(default=None, max_length=254)
    website_url: Optional[str] = Field(default=None, max_length=1000)
    crm_status: CrmStatusValue = "NEW"
    priority: PriorityValue = "MEDIUM"
    note: Optional[str] = Field(default=None, max_length=MAX_TEXT)
    # Create even when a similar business already exists.
    force: bool = False

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _strip_required(value, "Вкажи назву бізнесу")

    @field_validator("city_name", "region_name", "address", "phone", "email", "note")
    @classmethod
    def _optional(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)

    @field_validator("website_url")
    @classmethod
    def _website(cls, value: Optional[str]) -> Optional[str]:
        value = _strip_optional(value)
        return clean_http_url(value) if value else None


class LeadUpdate(BaseModel):
    """Change CRM fields or business data. Only the fields that are sent change.

    expected_* = the value the user saw: if it changed meanwhile (another tab, a bulk
    action), the request fails with 409 instead of silently overwriting it.
    """

    crm_status: Optional[CrmStatusValue] = None
    priority: Optional[PriorityValue] = None
    expected_crm_status: Optional[CrmStatusValue] = None
    expected_priority: Optional[PriorityValue] = None
    name: Optional[str] = Field(default=None, max_length=255)
    category_id: Optional[int] = Field(default=None, ge=1)
    city_name: Optional[str] = Field(default=None, max_length=255)
    address: Optional[str] = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _strip_required(value, "Назва не може бути порожньою")

    @field_validator("city_name", "address")
    @classmethod
    def _optional(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class BulkIds(BaseModel):
    business_ids: list[int] = Field(min_length=1, max_length=MAX_BATCH_BUSINESSES)

    @field_validator("business_ids")
    @classmethod
    def _ids(cls, values: list[int]) -> list[int]:
        return _unique_ids(values)


class BulkStatus(BulkIds):
    crm_status: CrmStatusValue


class BulkPriority(BulkIds):
    priority: PriorityValue


def _tag_name(value: str) -> str:
    text = " ".join((value or "").split())
    if not text:
        raise ValueError("Назва мітки не може бути порожньою")
    if len(text) > TAG_NAME_MAX:
        raise ValueError(f"Назва мітки — до {TAG_NAME_MAX} символів")
    return text


class TagCreate(BaseModel):
    name: str = Field(max_length=200)
    color: TagColorValue = "gray"

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _tag_name(value)


class TagUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    color: Optional[TagColorValue] = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _tag_name(value)


class LeadTagAdd(BaseModel):
    """Add an existing tag (tag_id) or a tag by name (created when it does not exist)."""

    tag_id: Optional[int] = Field(default=None, ge=1)
    name: Optional[str] = Field(default=None, max_length=200)
    color: TagColorValue = "gray"

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _tag_name(value)


class BulkTags(BulkIds):
    tag_id: int = Field(ge=1)
    action: Literal["add", "remove"] = "add"


def _view_name(value: str) -> str:
    text = " ".join((value or "").split())
    if not text:
        raise ValueError("Назва вигляду не може бути порожньою")
    if len(text) > VIEW_NAME_MAX:
        raise ValueError(f"Назва вигляду — до {VIEW_NAME_MAX} символів")
    return text


class SavedViewCreate(BaseModel):
    name: str = Field(max_length=200)
    query: str = Field(default="", max_length=VIEW_QUERY_MAX)
    pinned: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _view_name(value)


class SavedViewUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    query: Optional[str] = Field(default=None, max_length=VIEW_QUERY_MAX)
    pinned: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _view_name(value)


class SavedViewOrder(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)

    @field_validator("ids")
    @classmethod
    def _ids(cls, values: list[int]) -> list[int]:
        return _unique_ids(values)


class BulkReminder(BulkIds):
    due_at: datetime
    text: str = Field(max_length=1000)
    # The browser's Date.getTimezoneOffset(): "the same day" of the duplicate check.
    tz_offset: Optional[int] = Field(default=None, ge=-840, le=840)

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return _strip_required(value, "Опиши наступну дію")


class ContactCreate(BaseModel):
    type: ContactTypeValue
    value: str = Field(max_length=500)
    source_url: Optional[str] = Field(default=None, max_length=500)
    is_primary: bool = False
    verified: bool = False

    @field_validator("value")
    @classmethod
    def _value(cls, value: str) -> str:
        return _strip_required(value, "Вкажи значення контакту")

    @field_validator("source_url")
    @classmethod
    def _source_url(cls, value: Optional[str]) -> Optional[str]:
        value = _strip_optional(value)
        return clean_http_url(value)[:500] if value else None


class ContactUpdate(BaseModel):
    """value / source_url: only for contacts added by a person. is_primary: only True."""

    value: Optional[str] = Field(default=None, max_length=500)
    source_url: Optional[str] = Field(default=None, max_length=500)
    is_primary: Optional[Literal[True]] = None
    verified: Optional[bool] = None

    @field_validator("value")
    @classmethod
    def _value(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _strip_required(value, "Вкажи значення контакту")

    @field_validator("source_url")
    @classmethod
    def _source_url(cls, value: Optional[str]) -> Optional[str]:
        value = _strip_optional(value)
        return clean_http_url(value)[:500] if value else None


class InteractionCreate(BaseModel):
    kind: InteractionKindValue
    text: str = Field(max_length=MAX_TEXT)
    occurred_at: Optional[datetime] = None
    # Stage 11.3, optional. An OUTBOUND record is refused for a "do not contact" lead.
    channel: Optional[ChannelValue] = None
    direction: Optional[DirectionValue] = None
    outcome: Optional[OutcomeValue] = None
    # Stage 12.1: open reminders of this lead that the recorded contact completes.
    close_reminder_ids: list[int] = Field(default_factory=list, max_length=50)

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return _strip_required(value, "Запис не може бути порожнім")

    @field_validator("close_reminder_ids")
    @classmethod
    def _close_ids(cls, value: list[int]) -> list[int]:
        if any(item < 1 for item in value):
            raise ValueError("Некоректний номер нагадування")
        return list(dict.fromkeys(value))


class InteractionUpdate(BaseModel):
    """Only the sent fields change; channel / direction / outcome can be cleared by
    sending null."""

    kind: Optional[InteractionKindValue] = None
    text: Optional[str] = Field(default=None, max_length=MAX_TEXT)
    occurred_at: Optional[datetime] = None
    channel: Optional[ChannelValue] = None
    direction: Optional[DirectionValue] = None
    outcome: Optional[OutcomeValue] = None

    @field_validator("text")
    @classmethod
    def _text(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _strip_required(value, "Запис не може бути порожнім")


class ReminderCreate(BaseModel):
    due_at: datetime
    text: str = Field(max_length=1000)

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return _strip_required(value, "Опиши наступну дію")


class ReminderUpdate(BaseModel):
    due_at: Optional[datetime] = None
    text: Optional[str] = Field(default=None, max_length=1000)
    is_done: Optional[bool] = None

    @field_validator("text")
    @classmethod
    def _text(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _strip_required(value, "Опиши наступну дію")
