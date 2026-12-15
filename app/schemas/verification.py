"""Pydantic schemas for website verification and contacts (stage 6).

Only data shapes live here: the logic is in app/services/verification and
app/services/contacts, the routes in app/api/routes/verification.py.
"""
from datetime import datetime
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.verification import WebsiteStatus
from app.schemas.discovery import JobOut

WebsiteStatusValue = Literal[
    "WEBSITE_FOUND", "WEBSITE_NOT_FOUND", "MANUAL_CONFIRMED_NO_WEBSITE", "UNCERTAIN",
    "WEBSITE_BROKEN",
]
CheckTriggerValue = Literal["AUTO", "MANUAL", "RECHECK"]
CheckStepValue = Literal[
    "SOURCE_FIELDS", "SEARCH_NAME", "SEARCH_NAME_CITY", "SEARCH_PHONE",
    "SEARCH_NAME_VARIANTS", "DOMAIN_PROBE", "CLASSIFY", "AGGREGATE", "MANUAL",
]
ClassificationValue = Literal["OWN_SITE", "SOCIAL", "DIRECTORY", "MAP", "OTHER"]

# These Literal types must stay in sync with the model constants
# (checked by tests/test_verification_schemas.py).

MAX_BATCH_BUSINESSES = 5000
# Filter values of the verification business list: a status or "not checked yet".
UNCHECKED = "UNCHECKED"
STATUS_FILTERS = (UNCHECKED, *WebsiteStatus.ALL)
# Stage 12.4 (verification list only): not checked yet or «Невизначено» — the businesses a
# person still has to decide on (Quick Review).
UNDETERMINED = "UNDETERMINED"
LIST_FILTERS = (*STATUS_FILTERS, UNDETERMINED)


def clean_http_url(value: str) -> str:
    """Accept only absolute http(s) URLs with a dotted host; add https:// if missing."""
    text = value.strip()
    if not text:
        raise ValueError("Вкажи адресу сайту")
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("Дозволені лише адреси http:// або https://")
    host = parts.hostname or ""
    if "." not in host or any(ch.isspace() for ch in text):
        raise ValueError("Некоректна адреса сайту")
    if parts.username or parts.password:
        raise ValueError("Адреса не може містити логін або пароль")
    if len(text) > 1000:
        raise ValueError("Адреса задовга (максимум 1000 символів)")
    return text


# ---------- output ----------

class WebsiteCheckEvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    check_id: int
    step: str
    source: Optional[str] = None
    query: Optional[str] = None
    url: Optional[str] = None
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    redirect_chain: Optional[list[Any]] = None
    classification: Optional[str] = None
    matches: Optional[dict[str, Any]] = None
    snippet: Optional[str] = None
    error: Optional[str] = None
    created_at: Optional[datetime] = None


class WebsiteCheckOut(BaseModel):
    """One check run without its evidence (for history lists)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    business_id: int
    job_id: Optional[int] = None
    triggered_by: str
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    status: Optional[str] = None
    confidence: Optional[float] = None
    reason: Optional[str] = None
    selected_url: Optional[str] = None
    found_urls: Optional[list[Any]] = None
    checked_domains: Optional[list[Any]] = None
    error_message: Optional[str] = None


class WebsiteCheckDetail(WebsiteCheckOut):
    evidence: list[WebsiteCheckEvidenceOut] = Field(default_factory=list)


class WebsiteCheckListResponse(BaseModel):
    items: list[WebsiteCheckOut]
    total: int


class BusinessWebsiteState(BaseModel):
    """The latest verification summary stored on the business."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    website_url: Optional[str] = None
    website_status: Optional[str] = None
    website_confidence: Optional[float] = None
    website_checked_at: Optional[datetime] = None


class ContactDetailOut(BaseModel):
    """A stored contact with its provenance."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    value: str
    value_raw: str
    source: str
    source_url: Optional[str] = None
    obtained_at: Optional[datetime] = None
    verification_status: Optional[str] = None
    is_primary: bool


class VerificationBusinessOut(BusinessWebsiteState):
    """A row of the verification list.

    Two different things, never mixed:
     - the business's current status: website_status / website_confidence /
       website_checked_at (+ status_is_manual). Only this is "the status";
     - the latest check result: last_check_* / last_reason / last_triggered_by.
       After a manual decision an automatic re-check may end with another status
       (e.g. UNCERTAIN): it is history, the current status stays manual.
    """

    category_name: Optional[str] = None
    city_name: Optional[str] = None
    address: Optional[str] = None
    # The website the latest check considers the business's own (if any).
    selected_url: Optional[str] = None
    # True when the status was set by a person and automatic checks keep it.
    status_is_manual: bool = False
    # The latest finished check (manual decisions included), not the current status.
    last_check_id: Optional[int] = None
    last_check_status: Optional[str] = None
    last_check_confidence: Optional[float] = None
    last_check_at: Optional[datetime] = None
    last_check_error: Optional[str] = None
    # True when that check did not change the status because it was set by a person.
    last_check_kept_manual: bool = False
    last_reason: Optional[str] = None
    last_triggered_by: Optional[str] = None
    contacts_count: int = 0
    main_contact: Optional[ContactDetailOut] = None


class VerificationBusinessList(BaseModel):
    items: list[VerificationBusinessOut]
    total: int
    limit: int
    offset: int


class NextUndeterminedOut(BaseModel):
    """Stage 12.4 (Quick Review): the next business without a decision in the list order."""

    id: Optional[int] = None
    # Businesses without a decision matching the filters (the one returned included).
    remaining: int = 0
    # Its index in the list with the list's own status filter (None: not in that list).
    position: Optional[int] = None
    # The search went past the end of the list and started again from the top.
    wrapped: bool = False


class BusinessIdsResponse(BaseModel):
    """Ids matching a filter, to start a job for all of them (at most MAX_BATCH_BUSINESSES)."""

    ids: list[int]
    total: int
    truncated: bool


class VerificationBusinessDetail(VerificationBusinessOut):
    source_urls: list[str] = Field(default_factory=list)
    contacts: list[ContactDetailOut] = Field(default_factory=list)


class PageVisitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    url: str
    final_url: Optional[str] = None
    status: Optional[int] = None
    contacts: int = 0
    error: Optional[str] = None


class ContactCollectionOut(BaseModel):
    """What one contact collection run did. Only published values are stored."""

    business_id: int
    site_url: Optional[str] = None
    site_skipped_reason: Optional[str] = None
    found: int
    added: int
    known: int
    added_by_type: dict[str, int]
    added_by_source: dict[str, int]
    pages: list[PageVisitOut]
    requests_made: int
    skipped_over_limit: int
    errors: list[str]
    contacts: list[ContactDetailOut]


class VerificationJobOut(JobOut):
    # Totals kept by the job: checked, WEBSITE_FOUND / ... per check result, check_skipped,
    # check_failed, manual_kept (checks that left a manual status as it was),
    # contacts_added, contacts_known, sites_read, site_errors, skipped, errors.
    stats: dict[str, int] = Field(default_factory=dict)


class VerificationJobListResponse(BaseModel):
    items: list[VerificationJobOut]
    total: int


# ---------- input ----------

class VerificationJobCreate(BaseModel):
    """Start a verification job for a set of businesses."""

    business_ids: list[int] = Field(min_length=1, max_length=MAX_BATCH_BUSINESSES)
    # Recheck businesses that already have a result. MANUAL_CONFIRMED_NO_WEBSITE is
    # still never overwritten by an automatic check.
    recheck: bool = False
    # Collect contacts after each check: stored sources always, the website only when
    # the business status is WEBSITE_FOUND.
    collect_contacts: bool = True

    @field_validator("business_ids")
    @classmethod
    def _unique_positive(cls, values: list[int]) -> list[int]:
        if any(value < 1 for value in values):
            raise ValueError("Ідентифікатори мають бути додатними")
        return list(dict.fromkeys(values))


class ManualWebsiteDecision(BaseModel):
    """A person's decision about a business's website.

    NO_WEBSITE  -> MANUAL_CONFIRMED_NO_WEBSITE
    HAS_WEBSITE -> WEBSITE_FOUND with the given URL (url is required)
    """

    decision: Literal["NO_WEBSITE", "HAS_WEBSITE"]
    url: Optional[str] = Field(default=None, max_length=1000)
    note: Optional[str] = Field(default=None, max_length=2000)
    # Stage 12.4: the status the person saw (UNCHECKED = none). If a decision made by a
    # person meanwhile differs from it, the request is refused (409) instead of silently
    # replacing that decision.
    expected_status: Optional[Literal[STATUS_FILTERS]] = None  # type: ignore[valid-type]

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def _check_url(self):
        if self.decision == "HAS_WEBSITE":
            if not self.url or not self.url.strip():
                raise ValueError("Для рішення «є сайт» вкажи адресу сайту")
            self.url = clean_http_url(self.url)
        else:
            self.url = None
        return self

    @property
    def status(self) -> str:
        if self.decision == "NO_WEBSITE":
            return WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
        return WebsiteStatus.WEBSITE_FOUND

