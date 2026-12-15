"""Excel export (stage 8): request and option models."""
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.verification import MAX_BATCH_BUSINESSES

LEAD_SHEETS = ("leads", "no_website", "not_found", "needs_check", "phones", "contacts",
               "interactions", "reminders", "demos", "summary")
LEAD_COLUMNS = ("id", "name", "category", "city", "region", "address", "coordinates", "phone",
                "email", "main_contact", "main_contact_type", "other_contacts", "website",
                "website_status", "website_confidence", "website_checked_at", "crm_status",
                "priority", "score", "tags", "created_at", "updated_at", "last_interaction_at",
                "next_action", "next_action_at", "notes", "sources", "source_url")
REPORT_SECTIONS = ("overview", "funnel", "geography", "categories", "websites", "contacts",
                   "activity", "timeline")

SheetKey = Literal[LEAD_SHEETS]  # type: ignore[valid-type]
ColumnKey = Literal[LEAD_COLUMNS]  # type: ignore[valid-type]


def _unique(values: Optional[list]) -> Optional[list]:
    if values is None:
        return None
    seen: list = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


class LeadExportRequest(BaseModel):
    """What to export. Filters and the sort order come in the query string, exactly as
    for GET /api/crm/leads (mode "filtered"); mode "all" ignores the filters."""

    mode: Literal["all", "selected", "filtered"]
    business_ids: list[int] = Field(default_factory=list, max_length=MAX_BATCH_BUSINESSES)
    sheets: Optional[list[SheetKey]] = Field(default=None, max_length=len(LEAD_SHEETS))
    columns: Optional[list[ColumnKey]] = Field(default=None, max_length=len(LEAD_COLUMNS))

    @field_validator("sheets", "columns")
    @classmethod
    def _dedupe(cls, values):
        return _unique(values)

    @field_validator("business_ids")
    @classmethod
    def _ids(cls, values: list[int]) -> list[int]:
        if any(value < 1 for value in values):
            raise ValueError("Некоректний id бізнесу")
        return _unique(values)

    @model_validator(mode="after")
    def _check(self):
        if self.mode == "selected" and not self.business_ids:
            raise ValueError("Не вибрано жодного ліда для експорту")
        if self.sheets is not None and not self.sheets:
            raise ValueError("Вибери хоча б один аркуш")
        if self.columns is not None and not self.columns:
            raise ValueError("Вибери хоча б одну колонку")
        return self


class ExportOption(BaseModel):
    key: str
    label: str
    default: bool = True
    required: bool = False
    hint: Optional[str] = None


class ExportPreset(BaseModel):
    """Stage 12.3: a ready choice of sheets and columns."""

    key: str
    label: str
    hint: str
    sheets: list[str]
    columns: list[str]


class LeadExportOptions(BaseModel):
    sheets: list[ExportOption]
    columns: list[ExportOption]
    max_leads: int
    max_selected: int
    presets: list[ExportPreset] = Field(default_factory=list)
    # above this many leads the dialog starts with the "leads" preset (stage 12.3)
    big_export: int = 20000
    big_preset: str = "leads"


class ExportJobOut(BaseModel):
    """A background export (stage 12.3): the real state, nothing estimated."""

    id: str
    state: Literal["running", "done", "failed", "cancelled"]
    phase: str
    phase_label: str
    done: int          # leads written (phase "rows") or sheets saved (phase "save")
    phase_total: int   # of how many
    total: int         # leads in the export
    percent: Optional[int] = None  # done / phase_total, only for "rows" and "save"
    elapsed: float     # seconds since the start (until the end once finished)
    error: Optional[str] = None
    code: Optional[str] = None
    leads: Optional[int] = None
    filename: Optional[str] = None
    size: Optional[int] = None


class ReportExportOptions(BaseModel):
    sections: list[ExportOption]
