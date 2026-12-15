"""Backups API models (stage 11.1)."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class BackupOut(BaseModel):
    name: str
    kind: str
    kind_label: str
    size: int
    created_at: Optional[datetime] = None
    app_version: Optional[str] = None
    alembic_revision: Optional[str] = None
    counts: dict[str, int] = Field(default_factory=dict)
    uploads_included: bool = False
    uploads_files: int = 0
    note: Optional[str] = None


class BackupList(BaseModel):
    items: list[BackupOut]
    directory: str
    total_size: int
    auto: bool
    interval_hours: int
    keep: dict[str, int]
    include_uploads: bool
    before_migration: bool
    last_auto_error: Optional[str] = None
    current_revision: Optional[str] = None
    head_revision: Optional[str] = None


class BackupCreate(BaseModel):
    include_uploads: Optional[bool] = None
    note: str = Field(default="", max_length=200)


class BackupCheck(BaseModel):
    name: str
    ok: bool = True
    alembic_revision: Optional[str] = None
    needs_upgrade: bool = False
    counts: dict[str, int] = Field(default_factory=dict)
    uploads_included: bool = False
    app_version: Optional[str] = None


class RestoreRequest(BaseModel):
    confirm: str = Field(max_length=40)


class RestoreOut(BaseModel):
    restored: BackupOut
    pre_restore: BackupOut
    upgraded: bool
    uploads_restored: bool
    from_revision: Optional[str] = None


class MaintenanceStatus(BaseModel):
    maintenance: bool
    reason: Optional[str] = None
