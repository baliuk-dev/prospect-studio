"""What a job handler sees: its session, payload, cursor, checkpoints and control checks."""
import threading
import time
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Job
from app.models.job import EventLevel
from app.models.mixins import utcnow
from app.workers.queue import add_event


class JobControl(Exception):
    """Base for control-flow signals raised inside a handler."""


class JobPaused(JobControl):
    pass


class JobCancelled(JobControl):
    pass


class JobInterrupted(JobControl):
    """The application is stopping. The job goes back to the queue."""


class JobFailed(Exception):
    """A handler gives up on purpose. The message is shown to the user."""


class JobContext:
    def __init__(
        self, db: Session, job: Job, settings: Settings,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        self.db = db
        self.job = job
        self.job_id = job.id
        self.settings = settings
        self.stop_event = stop_event or threading.Event()

    @property
    def payload(self) -> dict:
        return dict(self.job.payload or {})

    @property
    def cursor(self) -> dict:
        return dict(self.job.cursor or {})

    def event(self, message: str, *, level: str = EventLevel.INFO, source: Optional[str] = None) -> None:
        add_event(self.db, self.job_id, message, level=level, source=source)

    def checkpoint(
        self, *, cursor: Optional[dict] = None, progress_total: Optional[int] = None,
        progress_done: Optional[int] = None, found: int = 0, processed: int = 0,
        duplicates: int = 0, errors: int = 0, check: bool = True,
    ) -> None:
        """Commit the batch together with the cursor and counters, then check control flags.

        Results and the cursor are saved in one transaction, so a crash never loses
        saved work and never repeats it beyond the current batch.
        """
        job = self.job
        if cursor is not None:
            job.cursor = cursor
        if progress_total is not None:
            job.progress_total = progress_total
        if progress_done is not None:
            job.progress_done = progress_done
        job.found_count += found
        job.processed_count += processed
        job.duplicate_count += duplicates
        job.error_count += errors
        job.heartbeat_at = utcnow()
        self.db.commit()
        if check:
            self.check_control()

    def check_control(self) -> None:
        if self.stop_event.is_set():
            raise JobInterrupted()
        row = self.db.execute(
            select(Job.cancel_requested, Job.pause_requested).where(Job.id == self.job_id)
        ).one()
        self.db.commit()  # end the read transaction so later reads see fresh data
        if row.cancel_requested:
            raise JobCancelled()
        if row.pause_requested:
            raise JobPaused()

    def sleep(self, seconds: float) -> None:
        """Wait (e.g. before a retry) while staying responsive to pause / cancel / stop."""
        deadline = time.monotonic() + max(0.0, seconds)
        last_check = 0.0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            if self.stop_event.wait(min(0.5, remaining)):
                raise JobInterrupted()
            now = time.monotonic()
            if now - last_check >= 2.0:
                last_check = now
                self.check_control()

