"""Building API responses for imports and statistics."""
from collections import Counter
from datetime import datetime, timezone
from typing import Optional

from app.models import GeoImport
from app.schemas.geo import GeoImportInfo, GeoImportReport, LevelCount
from app.services.geo.parser import ParseResult
from app.services.geo.place_types import LEVEL_LABELS


def as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite returns naive datetimes; they are stored in UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def import_info(run: GeoImport) -> GeoImportInfo:
    return GeoImportInfo(
        id=run.id,
        filename=run.filename,
        label=run.label,
        imported_at=as_utc(run.imported_at),
        places_in_file=run.places_in_file,
        created=run.created_count,
        updated=run.updated_count,
        deactivated=run.deactivated_count,
    )


def build_report(
    parsed: ParseResult,
    *,
    filename: str,
    dry_run: bool,
    run: Optional[GeoImport] = None,
) -> GeoImportReport:
    counts = Counter(record.level for record in parsed.records.values())
    return GeoImportReport(
        filename=filename,
        dry_run=dry_run,
        imported_at=as_utc(run.imported_at) if run else None,
        rows_read=parsed.rows_read,
        ignored_rows=parsed.ignored_rows,
        skipped_rows=parsed.skipped_rows,
        places_in_file=len(parsed.records),
        duplicates=parsed.duplicates,
        level_mismatches=parsed.level_mismatches,
        orphans=parsed.hierarchy.orphans,
        by_level=[
            LevelCount(level=level, label=LEVEL_LABELS[level], count=counts.get(level, 0))
            for level in range(1, 6)
        ],
        created=run.created_count if run else None,
        updated=run.updated_count if run else None,
        unchanged=run.unchanged_count if run else None,
        deactivated=run.deactivated_count if run else None,
        reactivated=run.reactivated_count if run else None,
        warnings=parsed.report_warnings(),
    )

