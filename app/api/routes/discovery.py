from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.business import DuplicateStatus
from app.models.job import JobStatus, JobType
from app.schemas.discovery import (
    BusinessListResponse,
    DiscoveryJobCreate,
    DuplicateListResponse,
    JobEventOut,
    JobListResponse,
    JobOut,
    MergeRequest,
)
from app.services.deduplication import service as dedup
from app.services.discovery import views
from app.services.discovery.jobs import create_discovery_job
from app.workers import queue

router = APIRouter(prefix="/discovery", tags=["discovery"])


@router.post("/jobs", response_model=JobOut, status_code=201)
def create_job(data: DiscoveryJobCreate, db: Session = Depends(get_db)) -> JobOut:
    job = create_discovery_job(
        db,
        place_ids=data.place_ids,
        category_ids=data.category_ids,
        all_ukraine=data.all_ukraine,
        settings=get_settings(),
    )
    return views.job_out(job)


@router.get("/jobs", response_model=JobListResponse)
def list_jobs(
    status: Optional[list[str]] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> JobListResponse:
    statuses = [s for s in (status or []) if s in JobStatus.ALL] or None
    items, total = queue.list_jobs(
        db, job_type=JobType.DISCOVERY, statuses=statuses, limit=limit, offset=offset
    )
    return JobListResponse(items=[views.job_out(job) for job in items], total=total)


@router.get("/jobs/{job_id}", response_model=JobOut)
def read_job(job_id: int, db: Session = Depends(get_db)) -> JobOut:
    return views.job_out(queue.get_job(db, job_id))


@router.get("/jobs/{job_id}/events", response_model=list[JobEventOut])
def job_events(
    job_id: int,
    after_id: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[JobEventOut]:
    return [views.event_out(e) for e in queue.list_events(db, job_id, after_id=after_id, limit=limit)]


@router.get("/jobs/{job_id}/businesses", response_model=BusinessListResponse)
def job_businesses(
    job_id: int,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> BusinessListResponse:
    return views.job_businesses(db, job_id, limit=limit, offset=offset)


@router.post("/jobs/{job_id}/pause", response_model=JobOut)
def pause_job(job_id: int, db: Session = Depends(get_db)) -> JobOut:
    return views.job_out(queue.request_pause(db, job_id))


@router.post("/jobs/{job_id}/resume", response_model=JobOut)
def resume_job(job_id: int, db: Session = Depends(get_db)) -> JobOut:
    return views.job_out(queue.resume(db, job_id))


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: int, db: Session = Depends(get_db)) -> JobOut:
    return views.job_out(queue.request_cancel(db, job_id))


@router.get("/duplicates", response_model=DuplicateListResponse)
def list_duplicates(
    status: str = Query(default=DuplicateStatus.PENDING, pattern="^(PENDING|MERGED|REJECTED)$"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> DuplicateListResponse:
    return views.duplicates(db, status=status, limit=limit, offset=offset)


@router.post("/duplicates/{candidate_id}/merge")
def merge_duplicate(
    candidate_id: int, data: MergeRequest, db: Session = Depends(get_db)
) -> dict:
    keep = dedup.resolve_merge(db, candidate_id, data.keep_id)
    return {"status": DuplicateStatus.MERGED, "kept_business_id": keep.id}


@router.post("/duplicates/{candidate_id}/reject")
def reject_duplicate(candidate_id: int, db: Session = Depends(get_db)) -> dict:
    dedup.resolve_reject(db, candidate_id)
    return {"status": DuplicateStatus.REJECTED}

