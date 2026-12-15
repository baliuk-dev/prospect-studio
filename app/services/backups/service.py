"""Backups of the running app: create, list, upload, delete, restore; the daily schedule.

Restore (the user confirms it explicitly):
1. the archive is checked completely (structure, checksum, integrity, known revision);
2. refused while a search or a website check is running;
3. a "pre-restore" backup of the current state (database + uploads) is made first, so a
   restore can always be undone;
4. maintenance mode: new requests get 503, running ones finish;
5. the worker and background threads stop, the engine is closed;
6. the archive's database is copied INTO the current file with SQLite's backup API, the
   database is upgraded to the current version when the archive is older, uploads are
   swapped (when the archive has them);
7. the engine and the background threads start again.
If any step after 5 fails, the pre-restore copy is put back the same way.
"""
import logging
import shutil
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Optional

from app.core.config import BASE_DIR, Settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.services.backups import archive
from app.services.backups.archive import BackupError, BackupInfo
from app.services.backups.maintenance import state as maintenance

logger = logging.getLogger(__name__)

_create_lock = threading.Lock()
_restore_lock = threading.Lock()
CONFIRM_WORD = "ВІДНОВИТИ"


class BackupAppError(AppError):
    status_code = 400
    code = "backup_error"


@dataclass
class RestoreResult:
    restored: BackupInfo
    pre_restore: BackupInfo
    upgraded: bool
    uploads_restored: bool
    from_revision: Optional[str]


def db_path(settings: Settings) -> Path:
    path = settings.sqlite_path
    if path is None:
        raise BackupAppError("Резервні копії підтримуються для бази SQLite (файл "
                             "storage/prospect.db)")
    return path


def alembic_config(url: str):
    from alembic.config import Config

    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["skip_backup"] = True  # the restore made its own backup already
    return cfg


def revisions() -> tuple[set, str]:
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    return {rev.revision for rev in script.walk_revisions()}, script.get_current_head()


def keep_limits(settings: Settings) -> dict[str, int]:
    return {"daily": settings.backup_keep_daily,
            "pre-migration": settings.backup_keep_pre_migration,
            "pre-restore": settings.backup_keep_pre_restore}


def create(settings: Settings, kind: str = "manual", *, include_uploads: Optional[bool] = None,
           note: str = "") -> BackupInfo:
    path = db_path(settings)
    uploads = settings.backup_include_uploads if include_uploads is None else include_uploads
    if not _create_lock.acquire(timeout=300):
        raise ConflictError("Інша резервна копія ще створюється", code="backup_busy")
    try:
        try:
            info = archive.create_backup(
                path, settings.backups_dir, kind,
                uploads_dir=settings.uploads_dir if uploads else None,
                app_version=settings.app_version, note=note)
        except BackupError as exc:
            raise BackupAppError(str(exc)) from exc
        removed = archive.apply_retention(settings.backups_dir, keep_limits(settings))
        if removed:
            logger.info("Old backups removed: %s", ", ".join(removed))
        logger.info("Backup created: %s (%s bytes)", info.path, info.size)
        return info
    finally:
        _create_lock.release()


def list_backups(settings: Settings) -> list[BackupInfo]:
    return archive.list_dir(settings.backups_dir)


def get(settings: Settings, name: str) -> BackupInfo:
    if archive.parse_name(name) is None:
        raise NotFoundError("Резервну копію не знайдено")
    for item in list_backups(settings):
        if item.name == name:
            return item
    raise NotFoundError("Резервну копію не знайдено")


def delete(settings: Settings, name: str) -> None:
    item = get(settings, name)
    item.path.unlink(missing_ok=True)
    logger.info("Backup deleted: %s", item.name)


def save_upload(settings: Settings, stream: BinaryIO) -> BackupInfo:
    """A backup file chosen by the user: copied, checked, then listed as "uploaded"."""
    directory = settings.backups_dir
    directory.mkdir(parents=True, exist_ok=True)
    limit = settings.backup_max_upload_mb * 1024 * 1024
    handle = tempfile.NamedTemporaryFile(prefix=".upload-", suffix=".zip", dir=str(directory),
                                         delete=False)
    temp = Path(handle.name)
    try:
        size = 0
        with handle:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                size += len(block)
                if size > limit:
                    raise BackupAppError(f"Файл більший за {settings.backup_max_upload_mb} МБ")
                handle.write(block)
        known, head = revisions()
        try:
            archive.check_archive(temp, known_revisions=known, head=head, work_dir=directory)
        except BackupError as exc:
            raise BackupAppError(str(exc)) from exc
        name = archive.new_name(directory, "uploaded")
        target = directory / name
        temp.replace(target)
        return get(settings, name)
    finally:
        temp.unlink(missing_ok=True)


def check(settings: Settings, name: str) -> dict:
    item = get(settings, name)
    known, head = revisions()
    try:
        return archive.check_archive(item.path, known_revisions=known, head=head,
                                     work_dir=settings.backups_dir)
    except BackupError as exc:
        raise BackupAppError(str(exc)) from exc


def upgrade_database(url: str) -> None:
    from alembic import command

    command.upgrade(alembic_config(url), "head")


def _swap_uploads(settings: Settings, source: Path, stamp: str) -> None:
    """Put the archive's uploads in place; the current temporary geo files stay."""
    current = settings.uploads_dir
    fresh = settings.storage_dir / f".uploads-restore-{stamp}"
    old = settings.storage_dir / f".uploads-before-restore-{stamp}"
    shutil.rmtree(fresh, ignore_errors=True)
    archive.extract_uploads(source, fresh)
    if current.exists():
        current.rename(old)
    try:
        for name in archive.SKIP_UPLOAD_DIRS:
            if (old / name).exists() and not (fresh / name).exists():
                (old / name).rename(fresh / name)
        fresh.rename(current)
    except OSError:
        if old.exists() and not current.exists():
            old.rename(current)
        raise
    shutil.rmtree(old, ignore_errors=True)


def restore(settings: Settings, name: str, *, stop_services: Callable[[], None],
            start_services: Callable[[], None], busy_jobs: Callable[[], int]) -> RestoreResult:
    from app.database import readiness
    from app.database.session import dispose_engine, init_engine

    item = get(settings, name)
    manifest = check(settings, name)
    if not _restore_lock.acquire(blocking=False):
        raise ConflictError("Відновлення вже виконується", code="restore_busy")
    try:
        if busy_jobs():
            raise ConflictError("Зараз виконується пошук або перевірка сайтів. Зачекай "
                                "завершення або признач паузу в Lead Finder / Website "
                                "Verification і повтори", code="jobs_running")
        pre = create(settings, "pre-restore", include_uploads=True,
                     note=f"Перед відновленням {item.name}")
        url = settings.effective_database_url
        path = db_path(settings)
        maintenance.begin("restore")
        try:
            if not maintenance.wait_idle(timeout=30):
                raise ConflictError("Інші запити ще виконуються: повтори відновлення за "
                                    "хвилину", code="busy")
            stop_services()
            dispose_engine()
            work = Path(tempfile.mkdtemp(prefix=".restore-", dir=str(settings.backups_dir)))
            stamp = pre.name.split("-")[1] + pre.name.split("-")[2]
            try:
                restored_db = work / "restore.db"
                archive.extract_db(item.path, restored_db)
                archive.copy_into(restored_db, path)
                upgraded = bool(manifest.get("needs_upgrade"))
                if upgraded:
                    upgrade_database(url)
                uploads = bool((manifest.get("uploads") or {}).get("included"))
                if uploads:
                    _swap_uploads(settings, item.path, stamp)
            except Exception as exc:  # noqa: BLE001 - put the previous state back
                logger.exception("Restore of %s failed, returning the previous state", name)
                try:
                    previous = work / "previous.db"
                    archive.extract_db(pre.path, previous)
                    archive.copy_into(previous, path)
                except Exception:  # noqa: BLE001
                    logger.exception("Could not return the previous state automatically")
                    raise BackupAppError(
                        f"Відновлення не вдалося ({exc}), і попередній стан не повернуто "
                        f"автоматично. Зупини застосунок і віднови копію {pre.name} командою "
                        f".\\.venv\\Scripts\\python.exe scripts\\backup.py restore {pre.name}"
                    ) from exc
                raise BackupAppError(f"Відновлення не вдалося: {exc}. Попередній стан "
                                     f"повернуто (копія {pre.name})") from exc
            finally:
                shutil.rmtree(work, ignore_errors=True)
                readiness.forget(url)
                init_engine(url, echo=settings.sql_echo)
                start_services()
        finally:
            maintenance.end()
        logger.warning("Backup %s restored (previous state saved as %s)", item.name, pre.name)
        return RestoreResult(restored=item, pre_restore=pre, upgraded=upgraded,
                             uploads_restored=uploads,
                             from_revision=manifest.get("alembic_revision"))
    finally:
        _restore_lock.release()


class BackupScheduler:
    """Daily automatic backup while the app runs (BACKUP_AUTO)."""

    def __init__(self, settings: Settings, *, first_delay: float = 60.0,
                 check_every: float = 900.0) -> None:
        self.settings = settings
        self.first_delay = first_delay
        self.check_every = check_every
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_error: Optional[str] = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="backup-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self._thread = None

    def due(self) -> bool:
        from datetime import datetime, timedelta, timezone

        daily = [b for b in list_backups(self.settings) if b.kind == "daily" and b.created_at]
        if not daily:
            return True
        latest = max(b.created_at for b in daily)
        return datetime.now(timezone.utc) - latest >= timedelta(
            hours=self.settings.backup_interval_hours)

    def run_once(self) -> Optional[BackupInfo]:
        if maintenance.active or self.settings.sqlite_path is None \
                or not self.settings.sqlite_path.exists():
            return None
        try:
            if self.due():
                info = create(self.settings, "daily")
                self.last_error = None
                return info
        except Exception as exc:  # noqa: BLE001 - the app keeps working
            self.last_error = str(exc)
            logger.exception("Automatic backup failed")
        return None

    def _loop(self) -> None:
        if self._stop.wait(self.first_delay):
            return
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(self.check_every)
