"""Creating VERIFICATION jobs: validate the businesses and plan the work."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationAppError
from app.models import Business, Job
from app.models.job import JobType
from app.services.deduplication.service import resolve_live
from app.workers.queue import create_job

_CHUNK = 500  # keeps every IN (...) far below SQLite's parameter limit


def businesses_word(count: int) -> str:
    """Ukrainian plural: 1 бізнес, 2 бізнеси, 5 бізнесів, 21 бізнес, 12 бізнесів."""
    if count % 10 == 1 and count % 100 != 11:
        return f"{count} бізнес"
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return f"{count} бізнеси"
    return f"{count} бізнесів"


def live_business_ids(db: Session, business_ids: list[int]) -> list[int]:
    """Map ids to the businesses that are still alive (merged -> kept one), keep order.

    Raises ValidationAppError listing ids that do not exist or were deleted.
    """
    found: dict[int, Business] = {}
    for start in range(0, len(business_ids), _CHUNK):
        chunk = business_ids[start:start + _CHUNK]
        found.update({b.id: b for b in db.scalars(select(Business).where(Business.id.in_(chunk)))})

    live_ids: list[int] = []
    missing: list[int] = []
    for business_id in business_ids:
        business = found.get(business_id)
        live = resolve_live(db, business) if business is not None else None
        if live is None or live.is_deleted or live.merged_into_id is not None:
            missing.append(business_id)
        else:
            live_ids.append(live.id)
    if missing:
        raise ValidationAppError(
            "Деякі бізнеси не знайдено або видалено", details={"business_ids": missing[:100]}
        )
    return list(dict.fromkeys(live_ids))


def create_verification_job(
    db: Session, *, business_ids: list[int], recheck: bool = False,
    collect_contacts: bool = True,
) -> Job:
    ids = live_business_ids(db, business_ids)
    if len(ids) == 1:
        what = db.get(Business, ids[0]).name
    else:
        what = businesses_word(len(ids))
    title = f"Перевірка сайтів: {what}"
    if recheck:
        title += " · повторно"
    if not collect_contacts:
        title += " · без контактів"
    return create_job(
        db,
        job_type=JobType.VERIFICATION,
        title=title,
        payload={"business_ids": ids, "recheck": recheck, "collect_contacts": collect_contacts},
        progress_total=len(ids),
    )
