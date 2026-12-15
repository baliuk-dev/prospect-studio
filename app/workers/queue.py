"""DB-backed job queue: creation, control (pause / resume / cancel), claiming, recovery.

Status flow: QUEUED -> RUNNING -> (PAUSED | CANCELLING) -> COMPLETED | FAILED | CANCELLED.
A running job is only *asked* to pause or cancel (a flag); the worker reacts between batches.
"""
import logging
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.models import Job, JobEvent
from app.models.job import EventLevel, JobStatus
from app.models.mixins import utcnow

logger = logging.getLogger(__name__)


def add_event(
    db: Session, job_id: int, message: str, *, level: str = EventLevel.INFO,
    source: Optional[str] = None,
) -> None:
    db.add(JobEvent(job_id=job_id, level=level, message=message[:4000], source=source))


def create_job(
    db: Session, *, job_type: str, payload: Any, title: Optional[str] = None,
    progress_total: int = 0,
) -> Job:
    job = Job(
        type=job_type,
        status=JobStatus.QUEUED,
        title=(title or "")[:255] or None,
        payload=payload,
        progress_total=progress_total,
        progress_done=0,
        found_count=0,
        processed_count=0,
        duplicate_count=0,
        error_count=0,
        attempts=0,
        cancel_requested=False,
        pause_requested=False,
    )
    db.add(job)
    db.flush()
    add_event(db, job.id, "Завдання додано в чергу")
    db.commit()
    return job


def get_job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFoundError("Завдання не знайдено")
    return job


def list_jobs(
    db: Session, *, job_type: Optional[str] = None, statuses: Optional[list[str]] = None,
    limit: int = 50, offset: int = 0,
) -> tuple[list[Job], int]:
    conditions = []
    if job_type:
        conditions.append(Job.type == job_type)
    if statuses:
        conditions.append(Job.status.in_(statuses))
    total = db.scalar(select(func.count(Job.id)).where(*conditions)) or 0
    items = list(
        db.scalars(
            select(Job).where(*conditions).order_by(Job.id.desc()).limit(limit).offset(offset)
        )
    )
    return items, total


def list_events(
    db: Session, job_id: int, *, after_id: int = 0, limit: int = 200
) -> list[JobEvent]:
    get_job(db, job_id)
    return list(
        db.scalars(
            select(JobEvent)
            .where(JobEvent.job_id == job_id, JobEvent.id > after_id)
            .order_by(JobEvent.id)
            .limit(limit)
        )
    )


def request_pause(db: Session, job_id: int) -> Job:
    job = get_job(db, job_id)
    if job.status == JobStatus.QUEUED:
        job.status = JobStatus.PAUSED
        add_event(db, job.id, "Призупинено до запуску")
    elif job.status == JobStatus.RUNNING:
        job.pause_requested = True
        add_event(db, job.id, "Запит на паузу: зупиниться після поточного пакета")
    elif job.status != JobStatus.PAUSED:
        raise ConflictError("Це завдання не можна призупинити")
    db.commit()
    return job


def resume(db: Session, job_id: int) -> Job:
    """PAUSED or FAILED -> QUEUED. Work continues from the saved cursor."""
    job = get_job(db, job_id)
    if job.status not in (JobStatus.PAUSED, JobStatus.FAILED):
        raise ConflictError("Продовжити можна лише призупинене або невдале завдання")
    job.status = JobStatus.QUEUED
    job.pause_requested = False
    job.cancel_requested = False
    job.finished_at = None
    job.error_message = None
    add_event(db, job.id, "Продовжено: завдання знову в черзі")
    db.commit()
    return job


def request_cancel(db: Session, job_id: int) -> Job:
    job = get_job(db, job_id)
    if job.status in (JobStatus.QUEUED, JobStatus.PAUSED):
        job.status = JobStatus.CANCELLED
        job.finished_at = utcnow()
        add_event(db, job.id, "Скасовано")
    elif job.status == JobStatus.RUNNING:
        job.status = JobStatus.CANCELLING
        job.cancel_requested = True
        add_event(db, job.id, "Запит на скасування: зупиниться після поточного пакета")
    elif job.status != JobStatus.CANCELLING:
        raise ConflictError("Завершене завдання не можна скасувати")
    db.commit()
    return job


def claim_next(db: Session, *, exclude: frozenset = frozenset()) -> Optional[int]:
    """Atomically move the oldest QUEUED job to RUNNING. Returns its id or None."""
    statement = select(Job.id).where(Job.status == JobStatus.QUEUED)
    if exclude:
        statement = statement.where(Job.id.not_in(sorted(exclude)))
    candidate = db.scalar(statement.order_by(Job.id).limit(1))
    if candidate is None:
        return None
    now = utcnow()
    result = db.execute(
        update(Job)
        .where(Job.id == candidate, Job.status == JobStatus.QUEUED)
        .values(
            status=JobStatus.RUNNING,
            started_at=func.coalesce(Job.started_at, now),
            heartbeat_at=now,
            attempts=Job.attempts + 1,
        )
    )
    db.commit()
    return candidate if result.rowcount == 1 else None


def touch_heartbeat(db: Session, job_ids) -> None:
    ids = sorted(job_ids)
    if not ids:
        return
    db.execute(
        update(Job)
        .where(Job.id.in_(ids), Job.status.in_((JobStatus.RUNNING, JobStatus.CANCELLING)))
        .values(heartbeat_at=utcnow())
    )
    db.commit()


def recover_stale(
    db: Session, *, stale_seconds: int, exclude: frozenset = frozenset()
) -> int:
    """Jobs whose worker died (no heartbeat) go back to the queue and resume from the cursor."""
    cutoff = utcnow() - timedelta(seconds=stale_seconds)
    statement = select(Job).where(
        Job.status.in_((JobStatus.RUNNING, JobStatus.CANCELLING)),
        (Job.heartbeat_at.is_(None)) | (Job.heartbeat_at < cutoff),
    )
    if exclude:
        statement = statement.where(Job.id.not_in(sorted(exclude)))
    recovered = 0
    for job in db.scalars(statement):
        if job.cancel_requested or job.status == JobStatus.CANCELLING:
            job.status = JobStatus.CANCELLED
            job.finished_at = utcnow()
            add_event(db, job.id, "Скасовано під час відновлення після перезапуску")
        elif job.pause_requested:
            job.status = JobStatus.PAUSED
            job.pause_requested = False
            add_event(db, job.id, "Призупинено під час відновлення після перезапуску")
        else:
            job.status = JobStatus.QUEUED
            add_event(
                db, job.id,
                "Відновлено після перезапуску: продовжить зі збереженої позиції",
                level=EventLevel.WARNING,
            )
        recovered += 1
    db.commit()
    if recovered:
        logger.warning("Recovered %s stale job(s)", recovered)
    return recovered

