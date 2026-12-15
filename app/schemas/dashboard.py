from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

from app.schemas.crm import CrmSummary


class KpiItem(BaseModel):
    key: str
    label: str
    value: Optional[int]
    hint: str
    stage: int


class SystemInfo(BaseModel):
    version: str
    database_ok: bool
    migrations: Literal["applied", "not_applied", "unknown"]
    revision: Optional[str]
    db_size_bytes: Optional[int]
    tables_count: Optional[int]


class ModuleStatus(BaseModel):
    key: str
    label: str
    path: str
    stage: int
    ready: bool


class DashboardResponse(BaseModel):
    kpis: list[KpiItem]
    system: SystemInfo
    modules: list[ModuleStatus]
    generated_at: datetime
    # CRM block (stage 7). None while the CRM tables do not exist yet.
    crm: Optional[CrmSummary] = None
    # Stage 12.3: the Date.getTimezoneOffset() value "today" was counted with.
    tz_offset: Optional[int] = None

