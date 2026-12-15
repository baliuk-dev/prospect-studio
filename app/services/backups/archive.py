"""Backup archives: create, read and check. No application state is used here, so the
migration environment (migrations/env.py) and the CLI (scripts/backup.py) use the same
code as the running app.

Archive prospect-YYYYmmdd-HHMMSS-<kind>.zip:
- prospect.db    a consistent snapshot made with SQLite's online backup API (safe while
                 the app is running, WAL included);
- uploads/...    uploaded files (demo photos), optional; uploads/geo (temporary import
                 files) is never included;
- manifest.json  app version, migration revision, row counts, sizes and the SHA-256 of
                 prospect.db.
An archive is written to a temporary name and renamed when complete, so a half-written
file never looks like a backup.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterable, Optional

FORMAT = 1
DB_ENTRY = "prospect.db"
MANIFEST = "manifest.json"
UPLOADS = "uploads"
SKIP_UPLOAD_DIRS = ("geo",)

KINDS = ("manual", "daily", "pre-migration", "pre-restore", "uploaded")
KIND_LABELS = {
    "manual": "Вручну",
    "daily": "Щоденна (автоматично)",
    "pre-migration": "Перед оновленням бази",
    "pre-restore": "Перед відновленням",
    "uploaded": "Завантажена з файлу",
}
NAME_RE = re.compile(r"^prospect-(\d{8})-(\d{6})(?:-(\d{1,3}))?-("
                     + "|".join(re.escape(k) for k in KINDS) + r")\.zip$")
COUNT_TABLES = {
    "leads": "SELECT COUNT(*) FROM businesses WHERE is_deleted = 0 AND merged_into_id IS NULL",
    "contacts": "SELECT COUNT(*) FROM contacts WHERE deleted_at IS NULL",
    "interactions": "SELECT COUNT(*) FROM interactions",
    "reminders": "SELECT COUNT(*) FROM reminders",
    "demo_sites": "SELECT COUNT(*) FROM demo_sites",
    "tags": "SELECT COUNT(*) FROM tags",
}
# Archive checks (an uploaded file may be anything).
MAX_ENTRIES = 200000
MAX_ENTRY_BYTES = 20 * 1024 ** 3
MAX_RATIO = 1000


class BackupError(Exception):
    """A user-facing problem with a backup (message in Ukrainian)."""


@dataclass
class BackupInfo:
    name: str
    path: Path
    kind: str
    size: int
    created_at: Optional[datetime]
    manifest: dict = field(default_factory=dict)

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse_name(name: str) -> Optional[tuple[datetime, str]]:
    match = NAME_RE.match(name or "")
    if not match:
        return None
    try:
        stamp = datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return stamp.replace(tzinfo=timezone.utc), match.group(4)


def new_name(directory: Path, kind: str, now: Optional[datetime] = None) -> str:
    if kind not in KINDS:
        raise ValueError(kind)
    stamp = (now or _now()).strftime("%Y%m%d-%H%M%S")
    name = f"prospect-{stamp}-{kind}.zip"
    counter = 1
    while (directory / name).exists():
        counter += 1
        name = f"prospect-{stamp}-{counter}-{kind}.zip"
    return name


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def snapshot(db_path: Path, target: Path) -> None:
    """Consistent copy of a live SQLite database (the online backup API)."""
    if not db_path.exists():
        raise BackupError(f"Файл бази даних не знайдено: {db_path}")
    # A normal connection: a read-only one cannot open a WAL database without its -shm
    # file. The backup API only reads the source.
    source = sqlite3.connect(str(db_path), timeout=30)
    try:
        dest = sqlite3.connect(str(target))
        try:
            source.backup(dest, pages=4096)
            dest.execute("PRAGMA journal_mode=DELETE")  # one self-contained file
        finally:
            dest.close()
    finally:
        source.close()


def inspect_db(path: Path) -> dict:
    """Revision, counts and integrity of a database file (read-only)."""
    info: dict = {"alembic_revision": None, "counts": {}, "integrity": "unknown"}
    connection = sqlite3.connect(str(path))
    try:
        try:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            info["alembic_revision"] = row[0] if row else None
        except sqlite3.Error:
            pass
        for key, sql in COUNT_TABLES.items():
            try:
                info["counts"][key] = int(connection.execute(sql).fetchone()[0])
            except sqlite3.Error:
                continue
        try:
            result = connection.execute("PRAGMA quick_check").fetchone()
            info["integrity"] = result[0] if result else "unknown"
        except sqlite3.Error as exc:
            info["integrity"] = f"error: {exc}"
    finally:
        connection.close()
    return info


def _upload_files(uploads_dir: Optional[Path]) -> Iterable[tuple[Path, str]]:
    if uploads_dir is None or not uploads_dir.is_dir():
        return []
    root = uploads_dir.resolve()
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root)
        if relative.parts and relative.parts[0] in SKIP_UPLOAD_DIRS:
            continue
        if path.name.startswith(".") or path.name.endswith(".tmp"):
            continue
        files.append((path, f"{UPLOADS}/{relative.as_posix()}"))
    return files


def create_backup(db_path: Path, directory: Path, kind: str, *,
                  uploads_dir: Optional[Path] = None, app_version: str = "",
                  note: str = "") -> BackupInfo:
    """Write a new archive into directory. Raises BackupError."""
    directory.mkdir(parents=True, exist_ok=True)
    created = _now()
    name = new_name(directory, kind, created)
    work = Path(tempfile.mkdtemp(prefix=".backup-", dir=str(directory)))
    partial = directory / f".{name}.partial"
    try:
        copy = work / DB_ENTRY
        try:
            snapshot(db_path, copy)
        except sqlite3.Error as exc:
            raise BackupError(f"Не вдалося прочитати базу даних: {exc}") from exc
        info = inspect_db(copy)
        if info["integrity"] != "ok":
            raise BackupError("Перевірка цілісності знімка бази не пройшла: "
                              f"{info['integrity']}")
        uploads = list(_upload_files(uploads_dir))
        manifest = {
            "format": FORMAT, "app": "PROSPECT STUDIO", "app_version": app_version,
            "created_at": created.isoformat(), "kind": kind, "note": note[:200],
            "alembic_revision": info["alembic_revision"], "counts": info["counts"],
            "db_file": DB_ENTRY, "db_size": copy.stat().st_size, "db_sha256": sha256_file(copy),
            "uploads": {"included": uploads_dir is not None, "files": len(uploads),
                        "bytes": sum(p.stat().st_size for p, _ in uploads)},
        }
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as archive:
            archive.write(copy, DB_ENTRY)
            for path, arcname in uploads:
                archive.write(path, arcname, compress_type=zipfile.ZIP_STORED
                              if path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif")
                              else zipfile.ZIP_DEFLATED)
            archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        os.replace(partial, directory / name)
    except OSError as exc:
        raise BackupError(f"Не вдалося записати резервну копію: {exc}") from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if partial.exists():
            partial.unlink(missing_ok=True)
    final = directory / name
    return BackupInfo(name=name, path=final, kind=kind, size=final.stat().st_size,
                      created_at=created, manifest=manifest)


def safe_entry(name: str) -> bool:
    if not name or "\\" in name or name.startswith("/") or ":" in name or "\x00" in name:
        return False
    parts = PurePosixPath(name).parts
    if any(part in ("", ".", "..") for part in parts):
        return False
    if name in (DB_ENTRY, MANIFEST):
        return True
    return len(parts) >= 2 and parts[0] == UPLOADS


def read_manifest(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path) as archive:
            with archive.open(MANIFEST) as handle:
                data = json.loads(handle.read(1024 * 1024).decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}
    return data if isinstance(data, dict) else {}


def check_archive(path: Path, *, known_revisions: Optional[set] = None,
                  head: Optional[str] = None, work_dir: Optional[Path] = None) -> dict:
    """Full check before a restore: structure, sizes, checksum, integrity, revision.
    Returns the manifest (with "integrity" and the real revision). Raises BackupError."""
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise BackupError("Файл не є ZIP-архівом резервної копії") from exc
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES:
            raise BackupError("Забагато файлів в архіві")
        names = set()
        for entry in entries:
            if entry.is_dir():
                continue
            if not safe_entry(entry.filename):
                raise BackupError(f"Недопустимий шлях в архіві: {entry.filename[:120]}")
            if entry.file_size > MAX_ENTRY_BYTES or (
                    entry.compress_size and entry.file_size / max(entry.compress_size, 1)
                    > MAX_RATIO):
                raise BackupError(f"Підозрілий розмір файла в архіві: {entry.filename[:120]}")
            names.add(entry.filename)
        if MANIFEST not in names or DB_ENTRY not in names:
            raise BackupError("В архіві немає prospect.db або manifest.json: це не резервна "
                              "копія PROSPECT STUDIO")
        try:
            manifest = json.loads(archive.read(MANIFEST)[:1024 * 1024].decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise BackupError("Пошкоджений manifest.json") from exc
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
            raise BackupError("Невідомий формат резервної копії")
        temp = Path(tempfile.mkdtemp(prefix=".check-", dir=str(work_dir) if work_dir else None))
        try:
            target = temp / DB_ENTRY
            with archive.open(DB_ENTRY) as source, open(target, "wb") as dest:
                shutil.copyfileobj(source, dest, 1024 * 1024)
            expected = manifest.get("db_sha256")
            if expected and sha256_file(target) != expected:
                raise BackupError("Контрольна сума бази в архіві не збігається: файл "
                                  "пошкоджено")
            try:
                info = inspect_db(target)
            except sqlite3.Error as exc:
                raise BackupError(f"prospect.db в архіві не є базою SQLite: {exc}") from exc
        finally:
            shutil.rmtree(temp, ignore_errors=True)
    if info["integrity"] != "ok":
        raise BackupError(f"База в архіві пошкоджена: {info['integrity']}")
    revision = info["alembic_revision"]
    if revision is None:
        raise BackupError("База в архіві не має версії міграцій (alembic_version)")
    if known_revisions is not None and revision not in known_revisions:
        raise BackupError(f"База в архіві має невідому версію міграцій {revision}: її "
                          "створила новіша версія PROSPECT STUDIO. Онови застосунок")
    manifest = dict(manifest)
    manifest["integrity"] = info["integrity"]
    manifest["alembic_revision"] = revision
    manifest["counts"] = info["counts"]
    manifest["needs_upgrade"] = head is not None and revision != head
    return manifest


def extract_db(path: Path, target: Path) -> None:
    with zipfile.ZipFile(path) as archive, archive.open(DB_ENTRY) as source, \
            open(target, "wb") as dest:
        shutil.copyfileobj(source, dest, 1024 * 1024)


def extract_uploads(path: Path, target_dir: Path) -> int:
    """uploads/** of the archive into target_dir (names were checked by check_archive)."""
    target_dir.mkdir(parents=True, exist_ok=True)
    root = target_dir.resolve()
    count = 0
    with zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            if entry.is_dir() or not entry.filename.startswith(UPLOADS + "/"):
                continue
            if not safe_entry(entry.filename):
                raise BackupError(f"Недопустимий шлях в архіві: {entry.filename[:120]}")
            relative = PurePosixPath(entry.filename).relative_to(UPLOADS)
            destination = (root / Path(*relative.parts)).resolve()
            if root not in destination.parents:
                raise BackupError(f"Недопустимий шлях в архіві: {entry.filename[:120]}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, open(destination, "wb") as dest:
                shutil.copyfileobj(source, dest, 1024 * 1024)
            count += 1
    return count


def copy_into(source_db: Path, target_db: Path) -> None:
    """Replace the content of target_db with source_db through SQLite (the WAL and the
    shared memory of the target stay consistent; the file itself is not swapped)."""
    source = sqlite3.connect(str(source_db), timeout=30)
    try:
        dest = sqlite3.connect(str(target_db), timeout=30)
        try:
            source.backup(dest)
            dest.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            dest.close()
    finally:
        source.close()


def list_dir(directory: Path) -> list[BackupInfo]:
    if not directory.is_dir():
        return []
    items = []
    for path in directory.iterdir():
        parsed = parse_name(path.name)
        if parsed is None or not path.is_file():
            continue
        created, kind = parsed
        manifest = read_manifest(path)
        stamp = manifest.get("created_at")
        if isinstance(stamp, str):
            try:
                created = datetime.fromisoformat(stamp)
            except ValueError:
                pass
        items.append(BackupInfo(name=path.name, path=path, kind=kind, size=path.stat().st_size,
                                created_at=created, manifest=manifest))
    items.sort(key=lambda item: (item.created_at or datetime.min.replace(tzinfo=timezone.utc),
                                 item.name), reverse=True)
    return items


def apply_retention(directory: Path, keep: dict[str, int]) -> list[str]:
    """Remove the oldest archives of the kinds in keep beyond their limits."""
    removed = []
    by_kind: dict[str, list[BackupInfo]] = {}
    for item in list_dir(directory):
        by_kind.setdefault(item.kind, []).append(item)
    for kind, limit in keep.items():
        for item in by_kind.get(kind, [])[max(0, limit):]:
            try:
                item.path.unlink()
                removed.append(item.name)
            except OSError:
                continue
    return removed
