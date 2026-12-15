"""Dashboard data built from the real database state.

A KPI is None while its table (or column) does not exist yet. The numbers start
appearing by themselves once the corresponding stage creates the table.

Stage 12.3: one source for the page and the API. The page is rendered with the browser's
time zone (the ps_tz cookie, see timeutil.offset_from_cookie) and says which offset it
used, so dashboard.js asks /api/dashboard again only when the browser's offset differs
(first visit without the cookie, a time zone change). The business numbers (total,
website statuses, CRM statuses, priorities) come from one grouped pass over the live
leads instead of six COUNT / GROUP BY queries; the schema is inspected once per request.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.navigation import NAV_ITEMS
from app.schemas.dashboard import DashboardResponse, KpiItem, ModuleStatus, SystemInfo
from app.services.crm.stats import BusinessGroups, safe_crm_summary
from app.services.crm.timeutil import server_tz_offset
from app.services.system import database_size_bytes, migration_state

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class KpiSpec:
    key: str
    label: str
    table: str
    column: Optional[str]
    value: Optional[str]
    stage: int
    description: str


# Businesses merged into another record (or deleted) are not leads (stage 7).
_LIVE_COLUMNS = {"is_deleted", "merged_into_id"}
_LIVE_SQL = " AND is_deleted = :not_deleted AND merged_into_id IS NULL"


# Table and column names below are constants from this file, never user input.
KPI_SPECS: tuple[KpiSpec, ...] = (
    KpiSpec("leads_total", "Усього лідів", "businesses", None, None, 5,
            "Усі бізнеси в базі (без об'єднаних дублікатів)"),
    KpiSpec("confirmed_no_website", "Підтверджено без сайту", "businesses",
            "website_status", "MANUAL_CONFIRMED_NO_WEBSITE", 6,
            "Відсутність сайту підтверджена вручну"),
    KpiSpec("website_not_found", "Сайт не знайдено", "businesses",
            "website_status", "WEBSITE_NOT_FOUND", 6,
            "Автоматична перевірка не знайшла сайт"),
    KpiSpec("needs_verification", "Потребують перевірки", "businesses",
            "website_status", "UNCERTAIN", 6,
            "Недостатньо даних для висновку"),
    KpiSpec("demo_sites", "Демо-сайти", "demo_sites", None, None, 9,
            "Створені персональні демо"),
    KpiSpec("active_jobs", "Активні завдання", "jobs", "status", "RUNNING", 5,
            "Пошуки й перевірки, що виконуються зараз"),
)


class _Schema:
    """Table and column names read once per dashboard (inspector answers are cached)."""

    def __init__(self, db: Session) -> None:
        self.inspector = inspect(db.get_bind())
        self.tables = set(self.inspector.get_table_names())
        self._columns: dict[str, set[str]] = {}

    def columns(self, table: str) -> set[str]:
        if table not in self._columns:
            self._columns[table] = {c["name"] for c in self.inspector.get_columns(table)}
        return self._columns[table]


def _count(db: Session, schema: "_Schema", spec: KpiSpec) -> Optional[int]:
    try:
        if spec.table not in schema.tables:
            return None
        columns = schema.columns(spec.table)
        live = spec.table == "businesses" and _LIVE_COLUMNS <= columns
        where, params = "WHERE 1 = 1", {}
        if live:
            where += _LIVE_SQL
            params["not_deleted"] = False
        if spec.column is not None:
            if spec.column not in columns:
                return None
            where += f" AND {spec.column} = :value"
            params["value"] = spec.value
        return db.execute(
            text(f"SELECT COUNT(*) FROM {spec.table} {where}"), params
        ).scalar_one()
    except SQLAlchemyError:
        logger.exception("Could not compute KPI %s", spec.key)
        db.rollback()
        return None


_GROUP_COLUMNS = {"crm_status", "priority", "website_status"} | _LIVE_COLUMNS


def _business_groups(db: Session, schema: "_Schema") -> Optional[BusinessGroups]:
    """{(crm_status, priority, website_status): live leads}: one pass (stage 12.3)."""
    try:
        if "businesses" not in schema.tables or not _GROUP_COLUMNS <= schema.columns("businesses"):
            return None
        return BusinessGroups.read(db)
    except SQLAlchemyError:
        logger.exception("Could not count the leads for the dashboard")
        db.rollback()
        return None


def _kpi_value(db: Session, schema: "_Schema", spec: KpiSpec,
               groups: Optional[BusinessGroups]) -> Optional[int]:
    if groups is not None and spec.table == "businesses":
        if spec.column is None:
            return groups.total
        if spec.column == "website_status":
            return groups.website.get(spec.value, 0)
    return _count(db, schema, spec)


def _kpi(spec: KpiSpec, value: Optional[int]) -> KpiItem:
    hint = spec.description if value is not None else f"Буде доступно після Етапу {spec.stage}"
    return KpiItem(key=spec.key, label=spec.label, value=value, hint=hint, stage=spec.stage)


def build_dashboard(db: Session, *, tz_offset: Optional[int] = None) -> DashboardResponse:
    """tz_offset: the browser's Date.getTimezoneOffset() ("today" of the reminders);
    None = the server's time zone. The response says which offset was used."""
    settings = get_settings()
    used_offset = server_tz_offset() if tz_offset is None else tz_offset

    database_ok = True
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Dashboard: database is unreachable")
        db.rollback()
        database_ok = False

    if database_ok:
        migrations, revision = migration_state(db)
        schema = _Schema(db)
        tables_count: Optional[int] = len(schema.tables - {"alembic_version"})
        groups = _business_groups(db, schema)
        kpis = [_kpi(spec, _kpi_value(db, schema, spec, groups)) for spec in KPI_SPECS]
        crm = safe_crm_summary(db, tz_offset=used_offset, tables=schema.tables,
                               business_columns=schema.columns("businesses")
                               if "businesses" in schema.tables else set(),
                               groups=groups)
    else:
        migrations, revision, tables_count = "unknown", None, None
        kpis = [_kpi(spec, None) for spec in KPI_SPECS]
        crm = None

    return DashboardResponse(
        kpis=kpis,
        system=SystemInfo(
            version=settings.app_version,
            database_ok=database_ok,
            migrations=migrations,
            revision=revision,
            db_size_bytes=database_size_bytes(settings.effective_database_url),
            tables_count=tables_count,
        ),
        modules=[
            ModuleStatus(
                key=item.key,
                label=item.label,
                path=item.path,
                stage=item.stage,
                ready=item.ready,
            )
            for item in NAV_ITEMS
        ],
        generated_at=datetime.now(timezone.utc),
        crm=crm,
        tz_offset=used_offset,
    )
