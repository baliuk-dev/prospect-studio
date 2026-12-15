"""Applying a parsed KATOTTG dataset to the database (create / update / deactivate)."""
import hashlib
import logging
import threading
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.models import GeoImport, GeoPlace
from app.models.mixins import utcnow
from app.services.geo.parser import GeoRecord, ParseResult, parse_tables
from app.services.geo.reader import read_tables

logger = logging.getLogger(__name__)

# Protection against importing a wrong (much smaller) file over a full dictionary.
SHRINK_GUARD_MIN = 1000
SHRINK_RATIO = 0.5

_lock = threading.Lock()


def analyze_file(path: Path) -> ParseResult:
    """Parse a file without touching the database."""
    return parse_tables(read_tables(path))


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sync_fields(place: GeoPlace, record: GeoRecord) -> tuple[bool, bool]:
    """Copy scalar fields. Returns (changed, was_reactivated)."""
    changed = False
    for attribute, value in (
        ("level", record.level),
        ("category", record.category),
        ("name", record.name),
        ("name_en", record.name_en or None),
        ("name_search", record.name_search),
        ("name_sort", record.name_sort),
    ):
        if getattr(place, attribute) != value:
            setattr(place, attribute, value)
            changed = True

    reactivated = False
    if not place.is_active:
        place.is_active = True
        changed = True
        reactivated = True
    return changed, reactivated


def apply_import(
    db: Session,
    parsed: ParseResult,
    *,
    filename: str,
    sha256: str,
    label: Optional[str] = None,
    force: bool = False,
) -> GeoImport:
    if not _lock.acquire(blocking=False):
        raise ConflictError("Імпорт довідника вже виконується. Дочекайся завершення.")
    try:
        return _apply(db, parsed, filename, sha256, label, force)
    except Exception:
        db.rollback()
        raise
    finally:
        _lock.release()


def _apply(
    db: Session,
    parsed: ParseResult,
    filename: str,
    sha256: str,
    label: Optional[str],
    force: bool,
) -> GeoImport:
    existing = {place.katottg_code: place for place in db.scalars(select(GeoPlace))}
    active_existing = sum(1 for place in existing.values() if place.is_active)
    total_new = len(parsed.records)

    if (
        not force
        and active_existing >= SHRINK_GUARD_MIN
        and total_new < active_existing * SHRINK_RATIO
    ):
        raise ConflictError(
            f"Файл містить лише {total_new} об'єктів, а в базі зараз {active_existing} активних. "
            "Схоже, це неповний файл. Якщо це навмисно, увімкни дозвіл на імпорт меншого файла.",
            code="geo_import_shrink",
        )

    run = GeoImport(
        filename=filename[:255],
        sha256=sha256,
        label=label or None,
        imported_at=utcnow(),
        rows_read=parsed.rows_read,
        places_in_file=total_new,
        skipped_count=parsed.skipped_rows,
        warnings=parsed.report_warnings(),
    )
    db.add(run)

    objects: dict[str, GeoPlace] = dict(existing)
    new_codes: set[str] = set()
    touched: set[str] = set()
    reactivated = 0

    # Phase 1: scalar fields. New rows get their ids on flush.
    for code, record in parsed.records.items():
        place = objects.get(code)
        if place is None:
            place = GeoPlace(
                katottg_code=code,
                level=record.level,
                category=record.category,
                name=record.name,
                name_en=record.name_en or None,
                name_search=record.name_search,
                name_sort=record.name_sort,
                is_active=True,
            )
            db.add(place)
            objects[code] = place
            new_codes.add(code)
            continue
        changed, was_reactivated = _sync_fields(place, record)
        if changed:
            touched.add(code)
        if was_reactivated:
            reactivated += 1
    db.flush()

    # Phase 2: hierarchy links (all ids exist now).
    hierarchy = parsed.hierarchy
    for code in parsed.records:
        place = objects[code]
        parent_code = hierarchy.parents.get(code)
        region_code = hierarchy.regions.get(code)
        parent_id = objects[parent_code].id if parent_code else None
        region_id = objects[region_code].id if region_code else None

        links_changed = False
        if place.parent_id != parent_id:
            place.parent_id = parent_id
            links_changed = True
        if place.region_id != region_id:
            place.region_id = region_id
            links_changed = True
        if links_changed and code not in new_codes:
            touched.add(code)

    # Objects that disappeared from the file are deactivated, never deleted.
    deactivated = 0
    for code, place in existing.items():
        if code not in parsed.records and place.is_active:
            place.is_active = False
            deactivated += 1

    run.created_count = len(new_codes)
    run.updated_count = len(touched)
    run.unchanged_count = total_new - len(new_codes) - len(touched)
    run.deactivated_count = deactivated
    run.reactivated_count = reactivated

    db.commit()
    logger.info(
        "KATOTTG import %s: created=%s updated=%s unchanged=%s deactivated=%s reactivated=%s",
        filename,
        run.created_count,
        run.updated_count,
        run.unchanged_count,
        deactivated,
        reactivated,
    )
    return run

