"""Excel export of the lead base (stage 8).

POST /api/exports/leads: the body says what to export (mode, ids, sheets, columns);
filters and the sort order come in the query string exactly as for GET /api/crm/leads,
so "filtered" exports every lead the list finds, not one page. The report page also sends
its period (period / date_from / date_to, the lead's creation date). The file is built in
a temporary file and deleted after it has been sent.

Stage 12.3: POST /api/exports/leads/jobs does the same in the background and answers at
once; GET /api/exports/jobs/{id} - the real progress, GET .../file - the file (once),
DELETE - cancel (app/services/exports/jobs.py). The synchronous POST stays as it was.
"""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.api.routes.crm import _pattern, lead_filters
from app.api.routes.reports import report_period
from app.database.session import get_db, get_session_factory
from app.models.mixins import utcnow
from app.schemas.exports import ExportJobOut, LeadExportOptions, LeadExportRequest
from app.services.crm import leads
from app.services.crm.leads import LeadFilters
from app.services.crm.timeutil import server_tz_offset
from app.services.exports import jobs
from app.services.exports.files import (
    XLSX_MEDIA_TYPE,
    acquire_slot,
    build_file,
    export_slot,
    release_slot,
    remove_quietly,
    safe_filename,
)
from app.services.exports.leads import (
    apply_period,
    check_size,
    export_options,
    fill_workbook,
    lead_ids,
)
from app.services.reports.period import Period, to_local
from app.services.reports.service import ensure_schema

router = APIRouter(prefix="/exports", tags=["exports"])


@router.get("/leads/options", response_model=LeadExportOptions)
def lead_export_options() -> LeadExportOptions:
    return export_options()


@router.post("/leads", response_class=FileResponse,
             responses={200: {"content": {XLSX_MEDIA_TYPE: {}}}})
def export_leads(data: LeadExportRequest,
                 filters: LeadFilters = Depends(lead_filters),
                 sort: str = Query(default="name", pattern=_pattern(leads.SORTS)),
                 direction: str = Query(default="asc", pattern="^(asc|desc)$"),
                 period: Period = Depends(report_period),
                 db: Session = Depends(get_db)) -> FileResponse:
    ensure_schema(db)
    leads.ensure_filters_ready(db, filters, sort)
    tz_offset = filters.tz_offset if filters.tz_offset is not None else server_tz_offset()
    filters = apply_period(filters, period)
    result = {}
    with export_slot():
        ids = lead_ids(db, data, filters, sort=sort, direction=direction)
        generated = utcnow()

        def fill(book) -> None:
            result["export"] = fill_workbook(db, book, data, filters, ids,
                                             tz_offset=tz_offset, generated=generated,
                                             period=period)

        path = build_file(fill)
    name = safe_filename(f"leads-{data.mode}", to_local(generated, tz_offset))
    return FileResponse(
        path, media_type=XLSX_MEDIA_TYPE, filename=name,
        background=BackgroundTask(remove_quietly, path),
        headers={"Cache-Control": "no-store", "X-Export-Leads": str(result["export"].leads)},
    )


# ---------- stage 12.3: background export with progress ----------

@router.post("/leads/jobs", response_model=ExportJobOut, status_code=202)
def start_lead_export(data: LeadExportRequest,
                      filters: LeadFilters = Depends(lead_filters),
                      sort: str = Query(default="name", pattern=_pattern(leads.SORTS)),
                      direction: str = Query(default="asc", pattern="^(asc|desc)$"),
                      period: Period = Depends(report_period),
                      db: Session = Depends(get_db)) -> ExportJobOut:
    """Checks what can be checked at once (schema, filters, the size limit), then builds
    the file in a thread. The answer comes right away; poll GET /api/exports/jobs/{id}."""
    ensure_schema(db)
    leads.ensure_filters_ready(db, filters, sort)
    tz_offset = filters.tz_offset if filters.tz_offset is not None else server_tz_offset()
    filters = apply_period(filters, period)
    total = check_size(db, data, filters)
    acquire_slot()

    def work(job: jobs.ExportJob) -> None:
        with get_session_factory()() as session:
            job.progress("ids", 0, total)
            ids = lead_ids(session, data, filters, sort=sort, direction=direction)
            job.total = len(ids)
            generated = utcnow()

            def fill(book) -> None:
                result = fill_workbook(session, book, data, filters, ids, tz_offset=tz_offset,
                                       generated=generated, period=period,
                                       progress=job.progress)
                job.leads = result.leads

            job.path = build_file(fill, on_save=lambda done, count: job.progress(
                "save", done, count))
            job.progress("save", 1, 1)
            job.filename = safe_filename(f"leads-{data.mode}", to_local(generated, tz_offset))

    try:
        job = jobs.start(work, total=total, release=release_slot)
    except BaseException:
        release_slot()
        raise
    return ExportJobOut(**job.snapshot())


@router.get("/jobs/{job_id}", response_model=ExportJobOut)
def export_job(job_id: str) -> ExportJobOut:
    return ExportJobOut(**jobs.get(job_id).snapshot())


@router.get("/jobs/{job_id}/file", response_class=FileResponse,
            responses={200: {"content": {XLSX_MEDIA_TYPE: {}}}})
def export_job_file(job_id: str) -> FileResponse:
    job = jobs.take_file(job_id)
    return FileResponse(
        job.path, media_type=XLSX_MEDIA_TYPE, filename=job.filename,
        background=BackgroundTask(jobs.forget, job_id),
        headers={"Cache-Control": "no-store", "X-Export-Leads": str(job.leads or 0)},
    )


@router.delete("/jobs/{job_id}", response_model=ExportJobOut)
def cancel_export_job(job_id: str) -> ExportJobOut:
    return ExportJobOut(**jobs.cancel(job_id).snapshot())
