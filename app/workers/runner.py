"""Job execution and the background worker thread.

JobRunner contract: a handler is `handler(ctx: JobContext) -> None`, registered per job
type. The worker is isolated behind this contract, so it can be replaced by Celery/RQ
later without touching the handlers.
"""
import logging
import threading
import time
from typing import Callable, Optional

from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.models import Job
from app.models.job import EventLevel, JobStatus
from app.models.mixins import utcnow
from app.workers import queue
from app.workers.context import (
    JobCancelled,
    JobContext,
    JobFailed,
    JobInterrupted,
    JobPaused,
)

logger = logging.getLogger(__name__)

Handler = Callable[[JobContext], None]


def run_job(
    session_factory: sessionmaker, job_id: int, handlers: dict[str, Handler],
    settings: Settings, stop_event: Optional[threading.Event] = None,
) -> str:
    """Run one claimed (RUNNING) job to a final or paused state. Returns the new status."""
    with session_factory() as db:
        job = db.get(Job, job_id)
        if job is None:
            return "MISSING"
        if job.status not in (JobStatus.RUNNING, JobStatus.CANCELLING):
            return job.status

        handler = handlers.get(job.type)
        if handler is None:
            job.status = JobStatus.FAILED
            job.error_message = f"Невідомий тип завдання: {job.type}"
            job.finished_at = utcnow()
            db.commit()
            return job.status

        ctx = JobContext(db, job, settings, stop_event)
        try:
            ctx.check_control()
            queue.add_event(db, job.id, f"Запущено (спроба {job.attempts})")
            db.commit()
            handler(ctx)
            db.refresh(job)
            job.status = JobStatus.COMPLETED
            job.finished_at = utcnow()
            job.cancel_requested = False
            job.pause_requested = False
            queue.add_event(db, job.id, "Завершено")
        except JobCancelled:
            db.rollback()
            db.refresh(job)
            job.status = JobStatus.CANCELLED
            job.finished_at = utcnow()
            queue.add_event(db, job.id, "Скасовано. Збережені результати залишились у базі")
        except JobPaused:
            db.rollback()
            db.refresh(job)
            job.status = JobStatus.PAUSED
            job.pause_requested = False
            queue.add_event(db, job.id, "Призупинено. Можна продовжити з цього місця")
        except JobInterrupted:
            db.rollback()
            db.refresh(job)
            job.status = JobStatus.QUEUED
            queue.add_event(
                db, job.id, "Застосунок зупиняється: завдання продовжиться після запуску",
                level=EventLevel.WARNING,
            )
        except JobFailed as exc:
            db.rollback()
            db.refresh(job)
            job.status = JobStatus.FAILED
            job.error_message = str(exc)[:2000]
            job.finished_at = utcnow()
            queue.add_event(db, job.id, f"Помилка: {exc}", level=EventLevel.ERROR)
        except Exception as exc:  # noqa: BLE001 - a job must never kill the worker
            logger.exception("Job %s failed", job_id)
            db.rollback()
            db.refresh(job)
            job.status = JobStatus.FAILED
            job.error_message = f"{type(exc).__name__}: {exc}"[:2000]
            job.finished_at = utcnow()
            queue.add_event(
                db, job.id, f"Неочікувана помилка: {job.error_message}", level=EventLevel.ERROR
            )
        db.commit()
        return job.status


class Worker:
    """Background thread: claims QUEUED jobs, runs up to `worker_concurrency` at once."""

    RECOVERY_EVERY_SECONDS = 30.0

    def __init__(
        self, session_factory: sessionmaker, settings: Settings, handlers: dict[str, Handler]
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.handlers = handlers
        self.stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._active: dict[int, threading.Thread] = {}
        self._lock = threading.Lock()

    @property
    def active_ids(self) -> frozenset:
        with self._lock:
            return frozenset(self._active)

    def start(self) -> None:
        if self._thread is not None:
            return
        self.stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)
        self._thread.start()
        logger.info("Worker started (concurrency %s)", self.settings.worker_concurrency)

    def stop(self, timeout: float = 10.0) -> None:
        self.stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout)
        for thread in list(self._active.values()):
            thread.join(timeout)
        self._thread = None
        logger.info("Worker stopped")

    def _run(self, job_id: int) -> None:
        try:
            run_job(self.session_factory, job_id, self.handlers, self.settings, self.stop_event)
        except Exception:  # noqa: BLE001
            logger.exception("Worker could not run job %s", job_id)
        finally:
            with self._lock:
                self._active.pop(job_id, None)

    def _tick(self, state: dict) -> None:
        now = time.monotonic()
        with self.session_factory() as db:
            if now - state["recovered_at"] >= self.RECOVERY_EVERY_SECONDS:
                state["recovered_at"] = now
                queue.recover_stale(
                    db, stale_seconds=self.settings.job_stale_seconds, exclude=self.active_ids
                )
            if now - state["heartbeat_at"] >= self.settings.job_heartbeat_seconds:
                state["heartbeat_at"] = now
                queue.touch_heartbeat(db, self.active_ids)
            while len(self.active_ids) < self.settings.worker_concurrency:
                if self.stop_event.is_set():
                    return
                job_id = queue.claim_next(db, exclude=self.active_ids)
                if job_id is None:
                    break
                thread = threading.Thread(
                    target=self._run, args=(job_id,), name=f"job-{job_id}", daemon=True
                )
                with self._lock:
                    self._active[job_id] = thread
                thread.start()

    def _loop(self) -> None:
        state = {"recovered_at": float("-inf"), "heartbeat_at": float("-inf")}
        while not self.stop_event.is_set():
            try:
                self._tick(state)
            except Exception:  # noqa: BLE001 - keep the worker alive
                logger.exception("Worker loop error")
            self.stop_event.wait(self.settings.worker_poll_seconds)

