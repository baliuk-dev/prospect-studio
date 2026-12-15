"""Reports API (stage 8): aggregated numbers for /reports and their Excel export.

Filters are the lead list's filters (the same dependency as GET /api/crm/leads), plus
the period: period=today|7d|30d|90d|all|custom with date_from / date_to (local dates,
inclusive) and tz_offset (Date.getTimezoneOffset() of the browser).
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.api.routes.crm import lead_filters
from app.core.errors import ValidationAppError
from app.database.session import get_db
from app.models.mixins import utcnow
from app.schemas.exports import REPORT_SECTIONS, ReportExportOptions
from app.schemas.reports import ReportOptions, ReportOut
from app.services.crm.leads import LeadFilters, ensure_filters_ready
from app.services.crm.timeutil import MAX_OFFSET
from app.services.exports.files import (
    XLSX_MEDIA_TYPE,
    build_file,
    export_slot,
    remove_quietly,
    safe_filename,
)
from app.services.exports.reports import fill_report, report_export_options
from app.services.reports.period import PERIODS, Period, resolve_period, to_local
from app.services.reports.service import build_report, ensure_schema, report_options

router = APIRouter(prefix="/reports", tags=["reports"])


def report_period(
    period: str = Query(default="all", pattern="^(" + "|".join(PERIODS) + ")$"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    tz_offset: Optional[int] = Query(default=None, ge=-MAX_OFFSET, le=MAX_OFFSET),
) -> Period:
    return resolve_period(period, date_from=date_from, date_to=date_to, tz_offset=tz_offset)


@router.get("", response_model=ReportOut)
def get_report(filters: LeadFilters = Depends(lead_filters),
               period: Period = Depends(report_period),
               db: Session = Depends(get_db)) -> ReportOut:
    ensure_filters_ready(db, filters)
    return build_report(db, filters, period)


@router.get("/options", response_model=ReportOptions)
def get_report_options(db: Session = Depends(get_db)) -> ReportOptions:
    return report_options(db)


@router.get("/export/options", response_model=ReportExportOptions)
def get_report_export_options() -> ReportExportOptions:
    return report_export_options()


@router.get("/export", response_class=FileResponse,
            responses={200: {"content": {XLSX_MEDIA_TYPE: {}}}})
def export_report(sections: Optional[list[str]] = Query(default=None),
                  filters: LeadFilters = Depends(lead_filters),
                  period: Period = Depends(report_period),
                  db: Session = Depends(get_db)) -> FileResponse:
    chosen = list(dict.fromkeys(sections or REPORT_SECTIONS))
    unknown = [key for key in chosen if key not in REPORT_SECTIONS]
    if unknown:
        raise ValidationAppError(f"Невідомий розділ звіту: {', '.join(unknown)}")
    ensure_schema(db)
    ensure_filters_ready(db, filters)
    with export_slot():
        report = build_report(db, filters, period, city_limit=None)
        generated = utcnow()
        path = build_file(lambda book: fill_report(book, report, chosen, generated))
    # One section (the section's Excel button): its key is in the file name.
    stem = f"report-{chosen[0]}" if len(chosen) == 1 else "report"
    name = safe_filename(stem, to_local(generated, period.tz_offset))
    return FileResponse(path, media_type=XLSX_MEDIA_TYPE, filename=name,
                        background=BackgroundTask(remove_quietly, path),
                        headers={"Cache-Control": "no-store"})
