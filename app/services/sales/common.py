"""Readiness and small shared helpers of stage 11.5 (migration 0012)."""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database.readiness import STAGE_11_5
from app.models.business import Business
from app.models.mixins import utcnow
from app.services import schema_guard
from app.services.deduplication.normalize import normalize_name
from app.workers.timeutil import as_utc

VERSION = "1.5.0"
WHAT = "комерційні пропозиції й угоди"


def ready(db: Session) -> bool:
    return schema_guard.is_ready(db, STAGE_11_5)


def ensure_ready(db: Session) -> None:
    schema_guard.ensure(db, STAGE_11_5, VERSION, WHAT)


def local_today(now: Optional[datetime] = None) -> date:
    """Today on this computer (proposal dates are calendar days of the person who works)."""
    return (as_utc(now) if now is not None else utcnow()).astimezone().date()


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def text_search(q: str, *columns):
    """Case-insensitive search that also works for Cyrillic on SQLite.

    SQLite's LIKE/lower() only fold ASCII, so the typed text is tried in its common case
    variants ("угода", "Угода", "УГОДА"); the lead name uses the normalised column.
    """
    text = q.strip()
    variants = list(dict.fromkeys([text, text.lower(), text.upper(), text.capitalize(),
                                   text.title()]))
    conditions = [column.like(f"%{escape_like(v)}%", escape="\\")
                  for column in columns for v in variants]
    name = normalize_name(text)
    if name:
        conditions.append(Business.name_normalized.like(f"%{escape_like(name)}%", escape="\\"))
    return or_(*conditions)
