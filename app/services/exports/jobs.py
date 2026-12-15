"""Lead exports in the background with real progress (stage 12.3).

POST /api/exports/leads/jobs starts a job and answers at once; the dialog polls
GET /api/exports/jobs/{id}: the phase, how many leads are written of how many, the
elapsed time, the error. A finished file is downloaded once from
GET /api/exports/jobs/{id}/file and deleted after it was sent; a file nobody fetched is
deleted after KEEP_SECONDS (and by files.cleanup_stale after a crash). DELETE cancels.

The numbers are the real state of the export: leads are counted chunk by chunk as they
are written, the file is saved sheet by sheet - there is no invented percentage.
The job reads the database in its own session (read-only, like the synchronous export)
and holds one of the export slots (files.MAX_PARALLEL) until it ends.
"""
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from app.core.errors import AppError, ConflictError, NotFoundError

logger = logging.getLogger(__name__)

KEEP_SECONDS = 15 * 60
PHASES = {
    "queued": "Підготовка",
    "ids": "Пошук лідів",
    "rows": "Запис лідів у файл",
    "summary": "Підсумок",
    "save": "Збереження файла Excel",
    "done": "Файл готовий",
    "failed": "Помилка",
    "cancelled": "Скасовано",
}


class ExportCancelled(Exception):
    """Raised from the progress callback when the job was cancelled."""


@dataclass
class ExportJob:
    id: str
    total: int = 0
    state: str = "running"  # running | done | failed | cancelled
    phase: str = "queued"
    done: int = 0
    phase_total: int = 0
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None
    error: Optional[str] = None
    code: Optional[str] = None
    leads: Optional[int] = None
    path: Optional[Path] = None
    filename: Optional[str] = None
    size: Optional[int] = None
    cancel: threading.Event = field(default_factory=threading.Event)

    def progress(self, phase: str, done: int, total: int) -> None:
        if self.cancel.is_set():
            raise ExportCancelled()
        self.phase, self.done, self.phase_total = phase, done, total

    def snapshot(self) -> dict:
        now = self.finished or time.time()
        # A percentage only where the steps are alike (lead rows). Saving goes sheet by
        # sheet, but one sheet («Ліди») takes most of the time: there the bar runs without
        # a number and the text says which sheet is being written.
        percent = None
        if self.phase == "rows" and self.phase_total:
            percent = round(100 * self.done / self.phase_total)
        return {
            "id": self.id, "state": self.state, "phase": self.phase,
            "phase_label": PHASES.get(self.phase, self.phase), "done": self.done,
            "phase_total": self.phase_total, "total": self.total, "percent": percent,
            "elapsed": round(now - self.started, 1), "error": self.error, "code": self.code,
            "leads": self.leads, "filename": self.filename, "size": self.size,
        }


_jobs: dict[str, ExportJob] = {}
_threads: dict[str, threading.Thread] = {}
_lock = threading.Lock()


def _forget_old(now: float) -> None:
    for job_id, job in list(_jobs.items()):
        if job.finished and now - job.finished > KEEP_SECONDS:
            _drop(job_id)


def _drop(job_id: str) -> None:
    job = _jobs.pop(job_id, None)
    _threads.pop(job_id, None)
    if job is not None and job.path is not None:
        from app.services.exports.files import remove_quietly
        remove_quietly(job.path)
        job.path = None


def start(work: Callable[[ExportJob], None], *, total: int,
          release: Callable[[], None]) -> ExportJob:
    """Run work(job) in a thread. work fills job.path / filename / leads; release() is
    called when the job ends (frees the export slot)."""
    with _lock:
        _forget_old(time.time())
        job = ExportJob(id=secrets.token_urlsafe(12), total=total)
        _jobs[job.id] = job

    def run() -> None:
        try:
            work(job)
            if job.path is not None:
                job.size = job.path.stat().st_size
            job.phase, job.state = "done", "done"
        except ExportCancelled:
            job.phase, job.state = "cancelled", "cancelled"
            _remove_file(job)
        except AppError as exc:
            job.phase, job.state, job.error, job.code = "failed", "failed", exc.message, exc.code
            _remove_file(job)
        except Exception:  # details go to the log only
            logger.exception("Background Excel export failed")
            job.phase, job.state = "failed", "failed"
            job.error = "Не вдалося сформувати файл Excel. Подробиці — у журналі застосунку."
            job.code = "export_failed"
            _remove_file(job)
        finally:
            job.finished = time.time()
            release()
            if job.cancel.is_set():
                _remove_file(job)

    thread = threading.Thread(target=run, name=f"export-{job.id}", daemon=True)
    with _lock:
        _threads[job.id] = thread
    thread.start()
    return job


def _remove_file(job: ExportJob) -> None:
    if job.path is not None:
        from app.services.exports.files import remove_quietly
        remove_quietly(job.path)
        job.path = None


def get(job_id: str) -> ExportJob:
    job = _jobs.get(job_id)
    if job is None:
        raise NotFoundError("Експорт не знайдено: файл уже завантажено, скасовано або "
                            "застосунок перезапущено.")
    return job


def take_file(job_id: str) -> ExportJob:
    """The finished job whose file is about to be sent (it is forgotten afterwards)."""
    job = get(job_id)
    if job.state != "done" or job.path is None or not job.path.exists():
        raise ConflictError("Файл ще не готовий.", code="export_not_ready")
    return job


def forget(job_id: str) -> None:
    with _lock:
        _drop(job_id)


def cancel(job_id: str) -> ExportJob:
    job = get(job_id)
    job.cancel.set()
    if job.state != "running":
        forget(job_id)
    return job


def cancel_all(timeout: float = 10.0) -> None:
    """Stop every running export (app shutdown, database restore)."""
    with _lock:
        running = [(job, _threads.get(job.id)) for job in _jobs.values()
                   if job.state == "running"]
    for job, _ in running:
        job.cancel.set()
    deadline = time.time() + timeout
    for _, thread in running:
        if thread is not None:
            thread.join(max(0.0, deadline - time.time()))


def wait(job_id: str, timeout: float = 30.0) -> ExportJob:
    """Tests: block until the job ends."""
    thread = _threads.get(job_id)
    if thread is not None:
        thread.join(timeout)
    return get(job_id)
