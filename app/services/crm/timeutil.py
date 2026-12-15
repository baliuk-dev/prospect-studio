"""Local day boundaries for reminders.

Times are stored in UTC. "Today" depends on the user's time zone: the browser sends
tz_offset = Date.getTimezoneOffset() (minutes, UTC minus local time: -120 for UTC+2).
Without it the time zone of the computer running the server is used (the app is local).
No tz database is needed (Windows has none by default).
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.models.mixins import utcnow

MAX_OFFSET = 14 * 60


def server_tz_offset(now: Optional[datetime] = None) -> int:
    local = (now or utcnow()).astimezone()
    offset = local.utcoffset() or timedelta(0)
    return -int(offset.total_seconds() // 60)


TZ_COOKIE = "ps_tz"  # stage 12.3: the browser's Date.getTimezoneOffset(), set by base.html


def offset_from_cookie(value: Optional[str]) -> Optional[int]:
    """The browser's offset from the ps_tz cookie; None when absent or not valid."""
    if not value:
        return None
    try:
        offset = int(value.strip())
    except ValueError:
        return None
    return offset if -MAX_OFFSET <= offset <= MAX_OFFSET else None


def to_utc(value: datetime) -> datetime:
    """Aware -> UTC. A naive value is read as the server's local time."""
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(timezone.utc)


def day_bounds(now: datetime, tz_offset: Optional[int]) -> tuple[datetime, datetime]:
    """(start of the local day, start of the next local day), both in UTC."""
    offset = server_tz_offset(now) if tz_offset is None else tz_offset
    shift = timedelta(minutes=offset)
    local = now.astimezone(timezone.utc) - shift
    start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    start = start_local + shift
    return start, start + timedelta(days=1)
