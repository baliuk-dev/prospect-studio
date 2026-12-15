"""Schemas of communications (stage 11.3): profile, templates, arguments, compose,
deep links, the one-click outreach log and the pre-contact brief."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.crm import (
    ChannelValue,
    CrmStatusValue,
    DirectionValue,
    InteractionOut,
    OutcomeValue,
    ReminderOut,
)
from app.schemas.publishing import ClientLinkOut

TemplateChannelValue = Literal[
    "ANY", "PHONE", "SMS", "VIBER", "TELEGRAM", "WHATSAPP", "INSTAGRAM", "FACEBOOK", "EMAIL",
]
ArgumentKindValue = Literal["ARGUMENT", "OBJECTION"]
MAX_BODY = 5000


def _clean(value: Optional[str]) -> str:
    return (value or "").strip()


def _required(value: str, message: str) -> str:
    value = _clean(value)
    if not value:
        raise ValueError(message)
    return value


# ---------- profile ----------

class Profile(BaseModel):
    """The user's own data for {{my_*}} template variables (app_settings "profile")."""

    name: str = Field(default="", max_length=120)
    company: str = Field(default="", max_length=120)
    position: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=200)
    website: str = Field(default="", max_length=300)
    telegram: str = Field(default="", max_length=100)
    signature: str = Field(default="", max_length=1000)

    @field_validator("*", mode="before")
    @classmethod
    def _strip(cls, value):
        return _clean(value) if isinstance(value, str) or value is None else value

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        if value and ("@" not in value or " " in value or value.startswith("@")
                      or value.endswith("@")):
            raise ValueError("Некоректна адреса e-mail")
        return value

    @field_validator("website")
    @classmethod
    def _website(cls, value: str) -> str:
        if value and not value.lower().startswith(("http://", "https://")):
            value = "https://" + value
        if value and (" " in value or "." not in value):
            raise ValueError("Некоректна адреса сайту")
        return value


# ---------- variables and templates ----------

class VariableOut(BaseModel):
    key: str
    label: str
    group: Literal["lead", "profile"]
    hint: str
    example: str


class TemplateIn(BaseModel):
    name: str = Field(max_length=120)
    channel: TemplateChannelValue = "ANY"
    category_id: Optional[int] = Field(default=None, ge=1)
    subject: Optional[str] = Field(default=None, max_length=200)
    body: str = Field(max_length=MAX_BODY)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _required(value, "Вкажи назву шаблону")

    @field_validator("body")
    @classmethod
    def _body(cls, value: str) -> str:
        return _required(value, "Текст шаблону не може бути порожнім")

    @field_validator("subject")
    @classmethod
    def _subject(cls, value: Optional[str]) -> Optional[str]:
        return _clean(value) or None


class TemplateUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    channel: Optional[TemplateChannelValue] = None
    category_id: Optional[int] = Field(default=None, ge=1)
    subject: Optional[str] = Field(default=None, max_length=200)
    body: Optional[str] = Field(default=None, max_length=MAX_BODY)
    is_active: Optional[bool] = None
    position: Optional[int] = Field(default=None, ge=0, le=100000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _required(value, "Вкажи назву шаблону")

    @field_validator("body")
    @classmethod
    def _body(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _required(value, "Текст шаблону не може бути порожнім")

    @field_validator("subject")
    @classmethod
    def _subject(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else (_clean(value) or None)


class TemplateOut(BaseModel):
    id: int
    name: str
    channel: str
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    subject: Optional[str] = None
    body: str
    is_active: bool
    position: int
    usage_count: int
    last_used_at: Optional[datetime] = None
    variables: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TemplateCheck(BaseModel):
    """POST /api/comms/templates/check: validate a text and show it on sample data."""

    subject: Optional[str] = Field(default=None, max_length=200)
    body: str = Field(default="", max_length=MAX_BODY)
    business_id: Optional[int] = Field(default=None, ge=1)


class MissingValue(BaseModel):
    key: str
    label: str
    hint: str


class TemplateCheckOut(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    preview: str = ""
    subject_preview: Optional[str] = None
    missing: list[MissingValue] = Field(default_factory=list)
    sample: bool = True  # True = rendered on sample data, False = on the chosen lead
    # Stage 12.1: which demo link {{demo_link}} gives for the chosen lead.
    client_link: Optional[ClientLinkOut] = None


# ---------- compose / links ----------

class LinkOut(BaseModel):
    channel: str
    label: str
    href: str
    # The text is already in the link (WhatsApp, SMS, e-mail); otherwise the UI copies it.
    prefilled: bool = False
    contact_id: Optional[int] = None
    contact_value: Optional[str] = None


class ComposeOut(BaseModel):
    business_id: int
    channel: Optional[str] = None
    template_id: Optional[int] = None
    template_name: Optional[str] = None
    # ready = every variable has a value; only then text / links are given.
    ready: bool
    text: Optional[str] = None
    subject: Optional[str] = None
    # The text with markers for the missing values (to show what to fill in).
    preview: str = ""
    missing: list[MissingValue] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    links: list[LinkOut] = Field(default_factory=list)
    templates: list[TemplateOut] = Field(default_factory=list)
    # Stage 12.1: the demo link of the text when the template uses {{demo_link}}.
    client_link: Optional[ClientLinkOut] = None


# ---------- one-click outreach log ----------

class OutreachCreate(BaseModel):
    channel: ChannelValue
    direction: DirectionValue = "OUTBOUND"
    outcome: OutcomeValue
    text: Optional[str] = Field(default=None, max_length=MAX_BODY)
    template_id: Optional[int] = Field(default=None, ge=1)
    contact_id: Optional[int] = Field(default=None, ge=1)
    occurred_at: Optional[datetime] = None
    # Change the CRM status at the same time (the person's explicit choice).
    crm_status: Optional[CrmStatusValue] = None
    expected_crm_status: Optional[CrmStatusValue] = None
    reminder_due_at: Optional[datetime] = None
    reminder_text: Optional[str] = Field(default=None, max_length=1000)
    # Stage 12.1: open reminders of this lead that the logged contact completes (closed in
    # the same transaction), and the browser's Date.getTimezoneOffset() for "the same day".
    close_reminder_ids: list[int] = Field(default_factory=list, max_length=50)
    tz_offset: Optional[int] = Field(default=None, ge=-840, le=840)

    @field_validator("close_reminder_ids")
    @classmethod
    def _close_ids(cls, value: list[int]) -> list[int]:
        if any(item < 1 for item in value):
            raise ValueError("Некоректний номер нагадування")
        return list(dict.fromkeys(value))

    @field_validator("text", "reminder_text")
    @classmethod
    def _text(cls, value: Optional[str]) -> Optional[str]:
        return _clean(value) or None


class OutreachOut(BaseModel):
    interaction: InteractionOut
    crm_status: str
    status_changed: bool = False
    reminder: Optional[ReminderOut] = None
    # Stage 12.1: the same open reminder already existed that day (it was kept, not doubled).
    reminder_reused: bool = False
    closed_reminders: list[int] = Field(default_factory=list)


# ---------- arguments ----------

class ArgumentIn(BaseModel):
    kind: ArgumentKindValue = "ARGUMENT"
    category_id: Optional[int] = Field(default=None, ge=1)
    title: str = Field(max_length=200)
    body: str = Field(max_length=3000)
    is_active: bool = True

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        return _required(value, "Вкажи заголовок")

    @field_validator("body")
    @classmethod
    def _body(cls, value: str) -> str:
        return _required(value, "Текст не може бути порожнім")


class ArgumentUpdate(BaseModel):
    kind: Optional[ArgumentKindValue] = None
    category_id: Optional[int] = Field(default=None, ge=1)
    title: Optional[str] = Field(default=None, max_length=200)
    body: Optional[str] = Field(default=None, max_length=3000)
    is_active: Optional[bool] = None
    position: Optional[int] = Field(default=None, ge=0, le=100000)

    @field_validator("title")
    @classmethod
    def _title(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _required(value, "Вкажи заголовок")

    @field_validator("body")
    @classmethod
    def _body(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else _required(value, "Текст не може бути порожнім")


class ArgumentOut(BaseModel):
    id: int
    kind: str
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    title: str
    body: str
    is_active: bool
    position: int
    created_at: datetime
    updated_at: datetime


# ---------- brief ----------

class BriefContact(BaseModel):
    id: int
    type: str
    value: str
    is_primary: bool
    channels: list[str] = Field(default_factory=list)


class BriefInteraction(BaseModel):
    occurred_at: datetime
    kind: str
    kind_label: str
    channel: Optional[str] = None
    direction: Optional[str] = None
    outcome: Optional[str] = None
    outcome_label: Optional[str] = None
    text: str


class BriefDemo(BaseModel):
    id: int
    title: str
    status: str
    # The link for the client (stage 12.1: the published page first; never a link that
    # opens only on this computer). The name stays for compatibility.
    share_url: Optional[str] = None
    updated_at: Optional[datetime] = None
    link: Optional[ClientLinkOut] = None


class BriefOut(BaseModel):
    business_id: int
    name: str
    category_name: Optional[str] = None
    city_name: Optional[str] = None
    crm_status: str
    crm_status_label: str
    priority_label: str
    do_not_contact: bool = False
    score: Optional[int] = None
    score_tier_label: Optional[str] = None
    score_reasons: list[str] = Field(default_factory=list)
    website_label: str
    website_url: Optional[str] = None
    website_checked_at: Optional[datetime] = None
    contacts: list[BriefContact] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    recommended_channel: Optional[str] = None
    recommended_reason: Optional[str] = None
    last_interactions: list[BriefInteraction] = Field(default_factory=list)
    attempts_without_answer: int = 0
    next_action: Optional[ReminderOut] = None
    demo: Optional[BriefDemo] = None
    talking_points: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    arguments: list[ArgumentOut] = Field(default_factory=list)
    objections: list[ArgumentOut] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    text: str


# ---------- stage 12.2: the recommended template of a lead ----------

RecommendationIntent = Literal["intro", "demo_ready", "follow_up", "none", "blocked"]


class TemplateRecommendation(BaseModel):
    """Which message fits this lead now, and why (rules over stored facts only).

    Nothing is sent and nothing changes: the card preselects the template and the channel,
    the person can choose another one and always sees the text before opening a messenger.
    intent "none" = no template is recommended (e.g. the client refused or just replied);
    "blocked" = DO_NOT_CONTACT, every contact action is blocked."""

    business_id: int
    intent: RecommendationIntent
    label: str
    reason: str
    template_id: Optional[int] = None
    template_name: Optional[str] = None
    channel: Optional[str] = None
    channel_label: Optional[str] = None
    # False only for DO_NOT_CONTACT; recontact False after a refusal (contact still possible).
    contact_allowed: bool = True
    recontact_advised: bool = True
    # The intent was asked for (Demo Studio → «Надіслати клієнту»), not chosen by the rules.
    forced: bool = False
    demo_id: Optional[int] = None
    warnings: list[str] = Field(default_factory=list)
    # What to do when the fitting template does not exist (deleted / renamed / inactive).
    hint: Optional[str] = None
