"""Schemas of search automation (stage 11.2): campaigns, runs, coverage, imports."""
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.discovery import JobOut


def _ids(values: list[int]) -> list[int]:
    if any(value < 1 for value in values):
        raise ValueError("Ідентифікатори мають бути додатними")
    return list(dict.fromkeys(values))


def _text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    place_ids: list[int] = Field(min_length=1, max_length=200)
    category_ids: list[int] = Field(min_length=1, max_length=50)
    verify: bool = True
    recheck: bool = False
    schedule_days: Optional[int] = Field(default=None, ge=1, le=90)
    is_active: bool = True
    note: Optional[str] = Field(default=None, max_length=2000)
    run_now: bool = True

    _unique = field_validator("place_ids", "category_ids")(classmethod(lambda cls, v: _ids(v)))

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Вкажи назву кампанії")
        return value

    @field_validator("note")
    @classmethod
    def _note(cls, value: Optional[str]) -> Optional[str]:
        return _text(value)


class CampaignUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    place_ids: Optional[list[int]] = Field(default=None, min_length=1, max_length=200)
    category_ids: Optional[list[int]] = Field(default=None, min_length=1, max_length=50)
    verify: Optional[bool] = None
    recheck: Optional[bool] = None
    schedule_days: Optional[int] = Field(default=None, ge=1, le=90)
    is_active: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("place_ids", "category_ids")
    @classmethod
    def _unique(cls, values: Optional[list[int]]) -> Optional[list[int]]:
        return None if values is None else _ids(values)

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Вкажи назву кампанії")
        return value

    @field_validator("note")
    @classmethod
    def _note(cls, value: Optional[str]) -> Optional[str]:
        return _text(value)


class NamedRef(BaseModel):
    id: int
    name: str


class RunOut(BaseModel):
    id: int
    status: str
    status_label: str
    stage: str
    stage_label: str
    trigger: str
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    error_message: Optional[str]
    stats: dict[str, Any]
    discovery_job: Optional[JobOut] = None
    verification_job: Optional[JobOut] = None


class CampaignOut(BaseModel):
    id: int
    name: str
    places: list[NamedRef]
    categories: list[NamedRef]
    units: int
    verify: bool
    recheck: bool
    schedule_days: Optional[int]
    is_active: bool
    next_run_at: Optional[datetime]
    last_run_at: Optional[datetime]
    note: Optional[str]
    created_at: Optional[datetime]
    running: bool
    last_run: Optional[RunOut] = None


class CampaignDetail(CampaignOut):
    runs: list[RunOut] = []


class CoverageCell(BaseModel):
    found: int = 0
    verified: int = 0
    no_site: int = 0
    in_work: int = 0
    clients: int = 0
    last_searched_at: Optional[datetime] = None
    searches: int = 0


class CoveragePlace(BaseModel):
    id: int
    name: str
    region: Optional[str] = None


class CoverageRow(BaseModel):
    place: CoveragePlace
    cells: dict[str, CoverageCell]
    total: CoverageCell


class CoverageCategory(BaseModel):
    id: int
    name: str
    slug: Optional[str] = None


class CoverageMatrix(BaseModel):
    categories: list[CoverageCategory]
    rows: list[CoverageRow]
    totals: CoverageCell
    column_totals: dict[str, CoverageCell]
    truncated: bool
    limit: int


# ---------- imports ----------

ImportField = Literal["name", "phone", "email", "website", "city", "region", "address",
                      "category", "instagram", "facebook", "telegram", "note"]
DuplicatePolicy = Literal["skip", "add_contacts", "create"]


class ImportOptions(BaseModel):
    """duplicates: skip (default) | add_contacts (only new contacts are added to the lead
    that already exists, nothing is overwritten) | create (a new lead anyway)."""

    duplicates: DuplicatePolicy = "skip"
    default_city: Optional[str] = Field(default=None, max_length=255)
    default_region: Optional[str] = Field(default=None, max_length=255)
    category_id: Optional[int] = Field(default=None, ge=1)
    tag_id: Optional[int] = Field(default=None, ge=1)
    crm_status: Literal["NEW", "TO_CONTACT"] = "NEW"
    # add_contacts mode only: also fill the EMPTY fields of the existing lead (website,
    # address, region, category). A filled field is never overwritten.
    fill_empty: bool = False

    @field_validator("default_city", "default_region")
    @classmethod
    def _strip(cls, value: Optional[str]) -> Optional[str]:
        return _text(value)


class ImportRequest(BaseModel):
    # column index (as a string) -> field; unknown / empty = the column is ignored
    mapping: dict[str, Optional[ImportField]] = Field(default_factory=dict)
    options: ImportOptions = Field(default_factory=ImportOptions)


class ImportColumn(BaseModel):
    index: int
    header: str
    samples: list[str]
    suggested: Optional[str] = None


class ImportRowResult(BaseModel):
    row: int
    name: Optional[str] = None
    action: str
    message: Optional[str] = None
    business_id: Optional[int] = None
    duplicate_of: Optional[int] = None
    warnings: list[str] = []


class ImportSummary(BaseModel):
    total: int = 0
    new: int = 0
    duplicates: int = 0
    file_duplicates: int = 0
    errors: int = 0
    warnings: int = 0
    contacts_added: int = 0
    updated: int = 0
    created: int = 0
    skipped: int = 0


class ImportOut(BaseModel):
    id: int
    filename: str
    file_kind: str
    status: str
    total_rows: int
    created_count: int
    updated_count: int
    duplicate_count: int
    error_count: int
    created_at: Optional[datetime]
    applied_at: Optional[datetime]
    columns: list[ImportColumn] = []
    mapping: dict[str, Optional[str]] = {}
    options: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None


class ImportPreview(BaseModel):
    batch: ImportOut
    summary: ImportSummary
    rows: list[ImportRowResult]


class ImportReport(BaseModel):
    batch: ImportOut
    summary: ImportSummary
    rows: list[ImportRowResult]
