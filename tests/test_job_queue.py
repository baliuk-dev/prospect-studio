import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.errors import ConflictError
from app.database.session import get_session_factory
from app.models import Job, JobEvent
from app.models.job import JobStatus
from app.models.mixins import utcnow
from app.workers import queue
from app.workers.context import JobFailed
from app.workers.runner import Worker, run_job


def new_job(db, job_type="TEST"):
    return queue.create_job(db, job_type=job_type, payload={"n": 3}, title="t", progress_total=3)


def claim_and_run(db, job, handler, stop_event=None):
    assert queue.claim_next(db) == job.id
    status = run_job(get_session_factory(), job.id, {job.type: handler}, get_settings(), stop_event)
    db.expire_all()
    return status


def counting_handler(ctx):
    start = ctx.cursor.get("next", 0)
    for index in range(start, 3):
        ctx.checkpoint(cursor={"next": index + 1}, progress_done=index + 1, found=1)


def test_create_and_claim(db):
    job = new_job(db)
    assert job.status == JobStatus.QUEUED
    assert queue.claim_next(db) == job.id
    db.refresh(job)
    assert job.status == JobStatus.RUNNING
    assert job.attempts == 1
    assert job.heartbeat_at is not None
    assert queue.claim_next(db) is None


def test_job_runs_to_completion(db):
    job = new_job(db)
    assert claim_and_run(db, job, counting_handler) == JobStatus.COMPLETED
    job = db.get(Job, job.id)
    assert (job.progress_done, job.found_count) == (3, 3)
    assert job.finished_at is not None


def test_pause_and_cancel_of_queued_jobs(db):
    job = new_job(db)
    assert queue.request_pause(db, job.id).status == JobStatus.PAUSED
    assert queue.resume(db, job.id).status == JobStatus.QUEUED
    assert queue.request_cancel(db, job.id).status == JobStatus.CANCELLED
    with pytest.raises(ConflictError):
        queue.request_cancel(db, job.id)
    with pytest.raises(ConflictError):
        queue.resume(db, job.id)


def test_pause_of_running_job_stops_between_batches_and_resumes(db):
    job = new_job(db)

    def handler(ctx):
        start = ctx.cursor.get("next", 0)
        for index in range(start, 3):
            if index == 1 and ctx.job.attempts == 1:
                queue.request_pause(db, job.id)  # user clicks "pause" meanwhile
            ctx.checkpoint(cursor={"next": index + 1}, progress_done=index + 1, found=1)

    assert claim_and_run(db, job, handler) == JobStatus.PAUSED
    assert db.get(Job, job.id).progress_done == 2
    queue.resume(db, job.id)
    assert claim_and_run(db, job, handler) == JobStatus.COMPLETED
    job = db.get(Job, job.id)
    assert (job.progress_done, job.found_count, job.attempts) == (3, 3, 2)


def test_cancel_of_running_job_keeps_saved_work(db):
    job = new_job(db)

    def handler(ctx):
        ctx.checkpoint(cursor={"next": 1}, progress_done=1, found=1)
        queue.request_cancel(db, job.id)
        ctx.checkpoint(cursor={"next": 2}, progress_done=2, found=1)
        raise AssertionError("must not get here")

    assert claim_and_run(db, job, handler) == JobStatus.CANCELLED
    job = db.get(Job, job.id)
    assert job.progress_done == 2
    assert job.found_count == 2


def test_failures_are_recorded_and_can_be_retried(db):
    job = new_job(db)

    def broken(ctx):
        ctx.checkpoint(cursor={"next": 1}, progress_done=1)
        raise RuntimeError("boom")

    assert claim_and_run(db, job, broken) == JobStatus.FAILED
    job = db.get(Job, job.id)
    assert "boom" in job.error_message
    assert job.cursor == {"next": 1}

    queue.resume(db, job.id)
    assert claim_and_run(db, job, counting_handler) == JobStatus.COMPLETED
    assert db.get(Job, job.id).found_count == 2  # units 2 and 3 only


def test_job_failed_signal(db):
    job = new_job(db)

    def handler(ctx):
        raise JobFailed("нічого не знайдено")

    assert claim_and_run(db, job, handler) == JobStatus.FAILED
    assert db.get(Job, job.id).error_message == "нічого не знайдено"


def test_unknown_job_type_fails(db):
    job = new_job(db, job_type="NOPE")
    queue.claim_next(db)
    assert run_job(get_session_factory(), job.id, {}, get_settings()) == JobStatus.FAILED


def test_app_stop_puts_the_job_back_in_the_queue(db):
    job = new_job(db)
    stop = threading.Event()

    def handler(ctx):
        ctx.checkpoint(cursor={"next": 1}, progress_done=1)
        stop.set()
        ctx.checkpoint(cursor={"next": 2}, progress_done=2)

    assert claim_and_run(db, job, handler, stop) == JobStatus.QUEUED
    assert db.get(Job, job.id).cursor == {"next": 2}


def test_stale_running_job_is_recovered_and_resumes_from_cursor(db):
    """Simulates a crash: RUNNING job, old heartbeat, cursor saved after unit 1."""
    job = new_job(db)
    queue.claim_next(db)
    db.execute(
        update(Job).where(Job.id == job.id).values(
            cursor={"next": 1}, progress_done=1, found_count=1,
            heartbeat_at=utcnow() - timedelta(minutes=10),
        )
    )
    db.commit()

    assert queue.recover_stale(db, stale_seconds=60) == 1
    db.expire_all()
    assert db.get(Job, job.id).status == JobStatus.QUEUED
    assert claim_and_run(db, job, counting_handler) == JobStatus.COMPLETED
    assert db.get(Job, job.id).found_count == 3
    messages = db.scalars(select(JobEvent.message).where(JobEvent.job_id == job.id)).all()
    assert any("Відновлено після перезапуску" in m for m in messages)


def test_fresh_heartbeat_is_not_recovered(db):
    job = new_job(db)
    queue.claim_next(db)
    assert queue.recover_stale(db, stale_seconds=60) == 0
    db.refresh(job)
    assert job.status == JobStatus.RUNNING


def test_stale_cancelling_job_becomes_cancelled(db):
    job = new_job(db)
    queue.claim_next(db)
    queue.request_cancel(db, job.id)
    db.execute(update(Job).values(heartbeat_at=utcnow() - timedelta(minutes=10)))
    db.commit()
    queue.recover_stale(db, stale_seconds=60)
    db.refresh(job)
    assert job.status == JobStatus.CANCELLED


def test_worker_thread_processes_the_queue(db):
    settings = get_settings().model_copy(update={"worker_poll_seconds": 0.2})
    jobs = [new_job(db) for _ in range(2)]
    worker = Worker(get_session_factory(), settings, {"TEST": counting_handler})
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            db.expire_all()
            if all(db.get(Job, j.id).status == JobStatus.COMPLETED for j in jobs):
                break
            time.sleep(0.1)
    finally:
        worker.stop()
    assert all(db.get(Job, j.id).status == JobStatus.COMPLETED for j in jobs)

