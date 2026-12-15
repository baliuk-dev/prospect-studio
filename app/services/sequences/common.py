"""Readiness, labels and due dates of stage 11.4."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.database.readiness import STAGE_11_4
from app.services import schema_guard
from app.services.crm.timeutil import server_tz_offset
from app.workers.timeutil import as_utc

VERSION = "1.4.0"
WHAT = "послідовності дотиків і сповіщення"


def ready(db: Session) -> bool:
    return schema_guard.is_ready(db, STAGE_11_4)


def ensure_ready(db: Session) -> None:
    schema_guard.ensure(db, STAGE_11_4, VERSION, WHAT)


def due_after(base: datetime, delay_days: int, hour: int) -> datetime:
    """When a step "in delay_days days" becomes due (UTC).

    0 days = right away (base). Otherwise the local day base + delay_days at `hour` (local
    time of this computer: the app is local, the scanner has no browser time zone).
    """
    base = as_utc(base)
    if delay_days <= 0:
        return base
    offset = server_tz_offset(base)
    local = base - timedelta(minutes=offset)
    target_local = (local.replace(hour=0, minute=0, second=0, microsecond=0)
                    + timedelta(days=delay_days, hours=hour))
    guess = target_local + timedelta(minutes=offset)
    # The offset of the target day (a daylight saving switch in between).
    return (target_local + timedelta(minutes=server_tz_offset(guess))).astimezone(timezone.utc)


def end_of_today(now: datetime, tz_offset: Optional[int] = None) -> datetime:
    from app.services.crm.timeutil import day_bounds

    return day_bounds(now, tz_offset)[1]
