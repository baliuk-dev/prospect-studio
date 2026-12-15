"""Read-side helpers for the discovery API."""
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Business, BusinessSource, Category, DuplicateCandidate, Job
from app.models.business import DuplicateStatus
from app.models.job import JobStatus
from app.schemas.discovery import (
    BusinessBrief,
    BusinessListResponse,
    ContactOut,
    DuplicateListResponse,
    DuplicateOut,
    JobEventOut,
    JobOut,
)
from app.workers.queue import get_job
from app.workers.timeutil import as_utc


def job_out(job: Job) -> JobOut:
    total = job.progress_total or 0
    percent = int(round(100 * job.progress_done / total)) if total else 0
    if job.status == JobStatus.COMPLETED:
        percent = 100
    return JobOut(
        id=job.id,
        type=job.type,
        status=job.status,
        title=job.title,
        progress_total=total,
        progress_done=job.progress_done,
        percent=max(0, min(100, percent)),
        found_count=job.found_count,
        processed_count=job.processed_count,
        duplicate_count=job.duplicate_count,
        error_count=job.error_count,
        attempts=job.attempts,
        error_message=job.error_message,
        cancel_requested=job.cancel_requested,
        pause_requested=job.pause_requested,
        can_pause=job.status in (JobStatus.QUEUED, JobStatus.RUNNING) and not job.pause_requested,
        can_resume=job.status in (JobStatus.PAUSED, JobStatus.FAILED),
        can_cancel=job.status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.PAUSED),
        created_at=as_utc(job.created_at),
        started_at=as_utc(job.started_at),
        finished_at=as_utc(job.finished_at),
        heartbeat_at=as_utc(job.heartbeat_at),
    )


def event_out(event) -> JobEventOut:
    return JobEventOut(
        id=event.id, level=event.level, message=event.message, source=event.source,
        created_at=as_utc(event.created_at),
    )


_LOAD = (selectinload(Business.contacts), selectinload(Business.sources))


def business_brief(business: Business, category_names: dict[int, str]) -> BusinessBrief:
    return BusinessBrief(
        id=business.id,
        name=business.name,
        category_name=category_names.get(business.category_id) if business.category_id else None,
        city_name=business.city_name,
        region_name=business.region_name,
        address=business.address,
        lat=business.lat,
        lon=business.lon,
        website_url=business.website_url,
        source_urls=[s.source_url for s in business.sources if s.source_url],
        contacts=[
            ContactOut(type=c.type, value=c.value_normalized, is_primary=c.is_primary)
            for c in business.contacts
            if c.deleted_at is None
        ],
        created_at=as_utc(business.created_at),
    )


def _category_names(db: Session) -> dict[int, str]:
    return dict(db.execute(select(Category.id, Category.name_uk)).all())


def job_businesses(db: Session, job_id: int, *, limit: int, offset: int) -> BusinessListResponse:
    get_job(db, job_id)
    ids = select(BusinessSource.business_id).where(BusinessSource.job_id == job_id)
    conditions = (Business.id.in_(ids), Business.is_deleted.is_(False))
    total = db.scalar(select(func.count(Business.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(Business).options(*_LOAD).where(*conditions)
        .order_by(Business.name_normalized, Business.id).limit(limit).offset(offset)
    )
    names = _category_names(db)
    return BusinessListResponse(
        items=[business_brief(b, names) for b in rows], total=total, limit=limit, offset=offset
    )


def duplicates(
    db: Session, *, status: Optional[str], limit: int, offset: int
) -> DuplicateListResponse:
    conditions = [DuplicateCandidate.status == (status or DuplicateStatus.PENDING)]
    total = db.scalar(select(func.count(DuplicateCandidate.id)).where(*conditions)) or 0
    candidates = list(
        db.scalars(
            select(DuplicateCandidate).where(*conditions)
            .order_by(DuplicateCandidate.score.desc(), DuplicateCandidate.id)
            .limit(limit).offset(offset)
        )
    )
    ids = {c.business_a_id for c in candidates} | {c.business_b_id for c in candidates}
    businesses = {
        b.id: b for b in db.scalars(select(Business).options(*_LOAD).where(Business.id.in_(ids)))
    }
    names = _category_names(db)
    items = [
        DuplicateOut(
            id=c.id, score=c.score, reasons=c.reasons or [], status=c.status,
            business_a=business_brief(businesses[c.business_a_id], names),
            business_b=business_brief(businesses[c.business_b_id], names),
            created_at=as_utc(c.created_at),
        )
        for c in candidates
        if c.business_a_id in businesses and c.business_b_id in businesses
    ]
    return DuplicateListResponse(items=items, total=total, limit=limit, offset=offset)

