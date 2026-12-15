"""Temporary export files and limits.

A file is built in storage/exports under a random name, sent to the browser and
deleted right after the response (also when building fails). Files left by a crash
are removed by the next export after STALE_SECONDS. No public links to local files.
"""
import logging
import os
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

from app.core.config import get_settings
from app.core.errors import AppError
from app.services.exports.jobs import ExportCancelled
from app.services.exports.xlsx import Book

logger = logging.getLogger(__name__)

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PREFIX = "export-"
STALE_SECONDS = 3600
MAX_PARALLEL = 2
_slots = threading.BoundedSemaphore(MAX_PARALLEL)


class ExportBusyError(AppError):
    status_code = 429
    code = "export_busy"


class ExportFailedError(AppError):
    status_code = 500
    code = "export_failed"


def exports_dir() -> Path:
    directory = get_settings().exports_dir
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def cleanup_stale(directory: Optional[Path] = None, *, now: Optional[float] = None) -> int:
    """Delete export files older than STALE_SECONDS. Returns how many were removed."""
    directory = directory or exports_dir()
    now = now or time.time()
    removed = 0
    for path in directory.glob(f"{PREFIX}*"):
        try:
            if path.is_file() and now - path.stat().st_mtime > STALE_SECONDS:
                path.unlink()
                removed += 1
        except OSError:
            logger.warning("Could not remove a stale export file %s", path.name)
    return removed


def remove_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove the export file %s", path.name)


def acquire_slot() -> None:
    """At most MAX_PARALLEL exports at a time: a large export must not starve the app."""
    if not _slots.acquire(blocking=False):
        raise ExportBusyError("Уже формується інший файл. Спробуй за хвилину.")


def release_slot() -> None:
    _slots.release()


@contextmanager
def export_slot():
    acquire_slot()
    try:
        yield
    finally:
        release_slot()


def build_file(fill: Callable[[Book], None], *,
               on_save: Optional[Callable[[int, int], None]] = None) -> Path:
    """Run `fill` on a new workbook and save it to a temporary file.

    on_save(sheets saved, sheets) reports the saving (stage 12.3 progress). Any failure
    removes the partial file and becomes ExportFailedError (the details go to the log
    only, never to the response); AppError (and a cancelled job) pass as they are.
    """
    directory = exports_dir()
    cleanup_stale(directory)
    handle, name = tempfile.mkstemp(prefix=PREFIX, suffix=".xlsx", dir=directory)
    os.close(handle)
    path = Path(name)
    book = Book()
    try:
        fill(book)
        book.save(path, progress=on_save)
    except (AppError, ExportCancelled):
        book.discard()
        remove_quietly(path)
        raise
    except Exception as exc:
        book.discard()
        remove_quietly(path)
        logger.exception("Excel export failed")
        raise ExportFailedError("Не вдалося сформувати файл Excel. Подробиці — у журналі "
                                "застосунку.") from exc
    return path


def safe_filename(kind: str, stamp) -> str:
    """ASCII-only download name: prospect-<kind>-YYYY-MM-DD_HHMM.xlsx."""
    kind = re.sub(r"[^a-z0-9-]+", "-", kind.lower()).strip("-") or "export"
    return f"prospect-{kind}-{stamp:%Y-%m-%d_%H%M}.xlsx"
