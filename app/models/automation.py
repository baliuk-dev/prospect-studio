"""Search automation (stage 11.2): campaigns, their runs, search coverage, imports.

- A campaign is a saved search (places x categories) with an optional schedule. Every
  run goes through the pipeline "search -> website verification -> score" using the
  existing job queue: the run only remembers which job does the current stage, so a
  restart of the app continues from the same place (jobs resume from their cursor).
- search_coverage remembers when a place x category was last searched (any job).
- An import batch is one uploaded CSV / Excel file: the column mapping, the options and
  the per-row report. Imports only add leads and contacts, nothing is overwritten.
"""
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class RunStatus:
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    ALL = (RUNNING, COMPLETED, FAILED, CANCELLED)
    FINAL = (COMPLETED, FAILED, CANCELLED)
    LABELS = {RUNNING: "Виконується", COMPLETED: "Завершено", FAILED: "Помилка",
              CANCELLED: "Скасовано"}


class RunStage:
    DISCOVERY = "DISCOVERY"
    VERIFICATION = "VERIFICATION"
    SCORING = "SCORING"
    DONE = "DONE"

    ALL = (DISCOVERY, VERIFICATION, SCORING, DONE)
    LABELS = {DISCOVERY: "Пошук", VERIFICATION: "Перевірка сайтів", SCORING: "Оцінка",
              DONE: "Готово"}


class RunTrigger:
    MANUAL = "MANUAL"
    SCHEDULE = "SCHEDULE"


class Campaign(TimestampMixin, Base):
    __tablename__ = "campaigns"
    __table_args__ = (Index("ix_campaigns_is_active_next_run_at", "is_active", "next_run_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    place_ids: Mapped[Any] = mapped_column(JSON, default=list)
    category_ids: Mapped[Any] = mapped_column(JSON, default=list)
    # Pipeline options: verify the websites of the found businesses (and recheck the
    # ones with a known status).
    verify: Mapped[bool] = mapped_column(Boolean, default=True)
    recheck: Mapped[bool] = mapped_column(Boolean, default=False)
    # NULL = only by hand; otherwise a new run every N days.
    schedule_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # The schedule is on (a paused campaign still runs by hand).
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                            nullable=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                            nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class CampaignRun(Base):
    __tablename__ = "campaign_runs"
    __table_args__ = (
        Index("ix_campaign_runs_campaign_id_started_at", "campaign_id", "started_at"),
        Index("ix_campaign_runs_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.RUNNING)
    stage: Mapped[str] = mapped_column(String(20), default=RunStage.DISCOVERY)
    trigger: Mapped[str] = mapped_column(String(20), default=RunTrigger.MANUAL)
    discovery_job_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    verification_job_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    # Live ids of the businesses the search returned (input of the next stages).
    business_ids: Mapped[Any] = mapped_column(JSON, nullable=True)
    stats: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow,
                                                 onupdate=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                            nullable=True)


class SearchCoverage(Base):
    """When a place x category was searched last (written by every DISCOVERY job)."""

    __tablename__ = "search_coverage"
    __table_args__ = (Index("ix_search_coverage_category_id", "category_id"),)

    place_id: Mapped[int] = mapped_column(ForeignKey("geo_places.id", ondelete="CASCADE"),
                                          primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"),
                                             primary_key=True)
    last_searched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_job_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_received: Mapped[int] = mapped_column(Integer, default=0)
    searches: Mapped[int] = mapped_column(Integer, default=0)


class ImportStatus:
    UPLOADED = "UPLOADED"
    APPLIED = "APPLIED"
    FAILED = "FAILED"


class ImportBatch(Base):
    __tablename__ = "import_batches"
    __table_args__ = (Index("ix_import_batches_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_kind: Mapped[str] = mapped_column(String(10))
    stored_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=ImportStatus.UPLOADED)
    columns: Mapped[Any] = mapped_column(JSON, nullable=True)
    mapping: Mapped[Any] = mapped_column(JSON, nullable=True)
    options: Mapped[Any] = mapped_column(JSON, nullable=True)
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    report: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                           nullable=True)
