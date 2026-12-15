"""Report periods: ready presets and a custom range, as UTC bounds [start, end).

A day is the user's local day: the browser sends tz_offset = Date.getTimezoneOffset()
(minutes, UTC minus local time), the same convention as the agenda (stage 7). Without
it the time zone of the computer running the server is used. One offset is applied to
the whole period (no tz database: Windows has none by default).
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app.core.errors import ValidationAppError
from app.models.mixins import utcnow
from app.services.crm.timeutil import day_bounds, server_tz_offset

PERIODS = ("today", "7d", "30d", "90d", "all", "custom")
PRESET_DAYS = {"today": 1, "7d": 7, "30d": 30, "90d": 90}
LABELS = {
    "today": "Сьогодні",
    "7d": "Останні 7 днів",
    "30d": "Останні 30 днів",
    "90d": "Останні 90 днів",
    "all": "Увесь час",
    "custom": "Власний період",
}
MIN_DATE = date(2000, 1, 1)
MAX_DATE = date(2100, 12, 31)
# Time series granularity: days up to a month, weeks up to half a year, then months.
DAY_BUCKET_MAX_DAYS = 31
WEEK_BUCKET_MAX_DAYS = 183
MONTH_BUCKET_MAX_DAYS = 3660


@dataclass(frozen=True)
class Period:
    key: str
    tz_offset: int
    start: Optional[datetime] = None      # UTC, inclusive; None = no lower bound
    end: Optional[datetime] = None        # UTC, exclusive; None = no upper bound
    date_from: Optional[date] = None      # local dates shown to the user (inclusive)
    date_to: Optional[date] = None

    @property
    def is_all(self) -> bool:
        return self.start is None and self.end is None

    @property
    def label(self) -> str:
        if self.date_from is None and self.date_to is None:
            return LABELS["all"]
        if self.key == "today":
            return f"{LABELS['today']} ({fmt_date(self.date_from)})"
        if self.date_from is None:
            return f"До {fmt_date(self.date_to)} включно"
        if self.date_to is None:
            return f"Від {fmt_date(self.date_from)}"
        if self.date_from == self.date_to:
            span = fmt_date(self.date_from)
        else:
            span = f"{fmt_date(self.date_from)} – {fmt_date(self.date_to)}"
        return f"{LABELS[self.key]}: {span}" if self.key in PRESET_DAYS else span

    @property
    def zone_label(self) -> str:
        return zone_label(self.tz_offset)

    def contains(self, column) -> list:
        """SQL conditions: column inside the period."""
        conditions = []
        if self.start is not None:
            conditions.append(column >= self.start)
        if self.end is not None:
            conditions.append(column < self.end)
        return conditions

    def local_date(self, value: datetime) -> date:
        return to_local(value, self.tz_offset).date()


def fmt_date(value: Optional[date]) -> str:
    return value.strftime("%d.%m.%Y") if value else ""


def zone_label(tz_offset: int) -> str:
    """UTC+02:00 for tz_offset = -120."""
    minutes = -tz_offset
    sign = "+" if minutes >= 0 else "-"
    minutes = abs(minutes)
    return f"UTC{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def to_local(value: datetime, tz_offset: int) -> datetime:
    """Naive local time of a stored (UTC) moment."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return (value.astimezone(timezone.utc) - timedelta(minutes=tz_offset)).replace(tzinfo=None)


def local_midnight_utc(day: date, tz_offset: int) -> datetime:
    """UTC moment of 00:00 local time on `day`."""
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(
        minutes=tz_offset)


def resolve_period(key: str = "all", *, date_from: Optional[date] = None,
                   date_to: Optional[date] = None, tz_offset: Optional[int] = None,
                   now: Optional[datetime] = None) -> Period:
    now = now or utcnow()
    offset = server_tz_offset(now) if tz_offset is None else tz_offset
    if key not in PERIODS:
        raise ValidationAppError("Невідомий період звіту")
    if key == "all":
        return Period(key="all", tz_offset=offset)
    today_start, tomorrow = day_bounds(now, offset)
    today = to_local(today_start, offset).date()
    if key in PRESET_DAYS:
        days = PRESET_DAYS[key]
        return Period(key=key, tz_offset=offset, start=today_start - timedelta(days=days - 1),
                      end=tomorrow, date_from=today - timedelta(days=days - 1), date_to=today)
    # custom
    if date_from is None and date_to is None:
        raise ValidationAppError("Для власного періоду вкажи дату «від» або «до»")
    for value in (date_from, date_to):
        if value is not None and not MIN_DATE <= value <= MAX_DATE:
            raise ValidationAppError(
                f"Дата має бути між {fmt_date(MIN_DATE)} і {fmt_date(MAX_DATE)}")
    if date_from and date_to and date_from > date_to:
        raise ValidationAppError("Дата «від» пізніша за дату «до»")
    return Period(
        key="custom", tz_offset=offset,
        start=local_midnight_utc(date_from, offset) if date_from else None,
        end=local_midnight_utc(date_to + timedelta(days=1), offset) if date_to else None,
        date_from=date_from, date_to=date_to,
    )


def bucket_for(first: date, last: date) -> str:
    span = (last - first).days + 1
    if span <= DAY_BUCKET_MAX_DAYS:
        return "day"
    if span <= WEEK_BUCKET_MAX_DAYS:
        return "week"
    if span <= MONTH_BUCKET_MAX_DAYS:
        return "month"
    return "year"


def bucket_start(day: date, bucket: str) -> date:
    if bucket == "week":
        return day - timedelta(days=day.weekday())  # Monday
    if bucket == "month":
        return day.replace(day=1)
    if bucket == "year":
        return day.replace(month=1, day=1)
    return day


def next_bucket(day: date, bucket: str) -> date:
    if bucket == "week":
        return day + timedelta(days=7)
    if bucket == "month":
        return (day.replace(day=28) + timedelta(days=4)).replace(day=1)
    if bucket == "year":
        return day.replace(year=day.year + 1, month=1, day=1)
    return day + timedelta(days=1)


MONTHS = ("січ", "лют", "бер", "кві", "тра", "чер", "лип", "сер", "вер", "жов", "лис", "гру")


def bucket_label(day: date, bucket: str) -> str:
    if bucket == "year":
        return str(day.year)
    if bucket == "month":
        return f"{MONTHS[day.month - 1]} {day.year}"
    if bucket == "week":
        end = day + timedelta(days=6)
        return f"{day.strftime('%d.%m')}–{end.strftime('%d.%m')}"
    return day.strftime("%d.%m")
