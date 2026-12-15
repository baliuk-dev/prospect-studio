"""Local calendar months for the forecast and the goals (one tz_offset, as in the reports)."""
from datetime import date, datetime

from app.services.reports.period import local_midnight_utc, to_local

NAMES = ("січень", "лютий", "березень", "квітень", "травень", "червень", "липень", "серпень",
         "вересень", "жовтень", "листопад", "грудень")


def first_day(day: date) -> date:
    return day.replace(day=1)


def shift(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def label(day: date) -> str:
    return f"{NAMES[day.month - 1]} {day.year}"


def local_month(value: datetime, tz_offset: int) -> date:
    return first_day(to_local(value, tz_offset).date())


def bounds(month: date, tz_offset: int) -> tuple[datetime, datetime]:
    """UTC [start, end) of a local month."""
    return (local_midnight_utc(month, tz_offset),
            local_midnight_utc(shift(month, 1), tz_offset))
