"""Reminders (next actions) and the agenda of planned actions.

Scopes of the agenda (open reminders unless noted), with the user's local day:
- overdue:  the time has passed (including earlier today);
- today:    from now until the end of the local day;
- upcoming: from tomorrow for `days` days;
- done:     done reminders, the most recently done first.
"""
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models import Business, Reminder
from app.models.crm import ActivityEntity
from app.models.mixins import utcnow
from app.schemas.crm import (
    AgendaItem,
    AgendaLead,
    AgendaResponse,
    ReminderCreate,
    ReminderOut,
    ReminderUpdate,
)
from app.services.crm import activity
from app.services.crm.common import get_lead, live_conditions, touch
from app.services.crm.contacts import contact_out, main_contacts
from app.services.crm.rules import ensure_contactable
from app.services.crm.timeutil import day_bounds, to_utc
from app.workers.timeutil import as_utc

SCOPES = ("overdue", "today", "upcoming", "done")
MAX_DAYS = 90
# Dates far in the past are almost always a typo (year 2002 instead of 2026).
EARLIEST_DUE = timedelta(days=366)


def reminder_out(row: Reminder, now: Optional[datetime] = None) -> ReminderOut:
    now = now or utcnow()
    due = as_utc(row.due_at)
    return ReminderOut(
        id=row.id, business_id=row.business_id, due_at=due, text=row.text,
        is_done=bool(row.is_done), done_at=as_utc(row.done_at),
        created_at=as_utc(row.created_at), updated_at=as_utc(row.updated_at),
        overdue=not row.is_done and due < now,
    )


def _check_due(value: datetime) -> datetime:
    due = to_utc(value)
    if due < utcnow() - EARLIEST_DUE:
        raise ValidationAppError("Дата нагадування надто далеко в минулому: перевір рік")
    return due


def list_reminders(db: Session, business_id: int, *, done_limit: int = 20) -> list[ReminderOut]:
    """Open reminders by due time, then the latest done ones."""
    now = utcnow()
    open_rows = db.scalars(select(Reminder).where(
        Reminder.business_id == business_id, Reminder.is_done.is_(False))
        .order_by(Reminder.due_at, Reminder.id)).all()
    done_rows = db.scalars(select(Reminder).where(
        Reminder.business_id == business_id, Reminder.is_done.is_(True))
        .order_by(Reminder.done_at.desc(), Reminder.id.desc()).limit(done_limit)).all()
    return [reminder_out(row, now) for row in [*open_rows, *done_rows]]


def add_reminder(db: Session, business_id: int, data: ReminderCreate, *,
                 commit: bool = True) -> ReminderOut:
    business = get_lead(db, business_id)
    ensure_contactable(business)
    row = Reminder(business_id=business_id, due_at=_check_due(data.due_at), text=data.text,
                   is_done=False)
    db.add(row)
    db.flush()
    activity.log(db, business_id, ActivityEntity.REMINDER, "created", entity_id=row.id,
                 new=row.text)
    touch(db, business_id)
    if commit:
        db.commit()
    return reminder_out(row)


def same_text(text: Optional[str]) -> str:
    """Reminder texts compared without case and extra spaces (stage 12.1)."""
    return " ".join((text or "").split()).casefold()


def open_same_day(db: Session, business_ids: list[int], due: datetime, text: str, *,
                  tz_offset: Optional[int] = None) -> dict[int, Reminder]:
    """Open reminders with the same text on the same local day as `due`, by lead (stage
    12.1: a bulk action or a logged contact does not plan the same thing twice)."""
    if not business_ids:
        return {}
    start, end = day_bounds(to_utc(due), tz_offset)
    wanted = same_text(text)
    found: dict[int, Reminder] = {}
    rows = db.scalars(select(Reminder).where(
        Reminder.business_id.in_(business_ids), Reminder.is_done.is_(False),
        Reminder.due_at >= start, Reminder.due_at < end).order_by(Reminder.id))
    for row in rows:
        if row.business_id not in found and same_text(row.text) == wanted:
            found[row.business_id] = row
    return found


def _rows_of_lead(db: Session, business_id: int, ids: list[int]) -> list[Reminder]:
    rows = list(db.scalars(select(Reminder).where(Reminder.id.in_(ids))))
    if len(rows) != len(set(ids)) or any(row.business_id != business_id for row in rows):
        raise ValidationAppError("Нагадування не знайдено в цьому ліді")
    return rows


def check_for_lead(db: Session, business_id: int, ids: list[int]) -> None:
    """Every id is a reminder of this lead (422 otherwise)."""
    if ids:
        _rows_of_lead(db, business_id, ids)


def close_for_lead(db: Session, business_id: int, ids: list[int]) -> list[int]:
    """Mark open reminders of one lead done (no commit): the logged contact completed them.
    An id of another lead is an error; one already done is left as it is."""
    if not ids:
        return []
    rows = _rows_of_lead(db, business_id, ids)
    now = utcnow()
    closed = []
    for row in sorted(rows, key=lambda r: r.id):
        if row.is_done:
            continue
        row.is_done, row.done_at, row.updated_at = True, now, now
        activity.log(db, business_id, ActivityEntity.REMINDER, "done", entity_id=row.id,
                     new=row.text)
        closed.append(row.id)
    if closed:
        db.flush()
    return closed


def _get(db: Session, reminder_id: int) -> tuple[Reminder, Business]:
    row = db.get(Reminder, reminder_id)
    if row is None:
        raise NotFoundError("Нагадування не знайдено")
    return row, get_lead(db, row.business_id)


def update_reminder(db: Session, reminder_id: int, data: ReminderUpdate) -> ReminderOut:
    row, business = _get(db, reminder_id)
    now = utcnow()
    logged = []
    if data.is_done is False and row.is_done:
        ensure_contactable(business)
        row.is_done, row.done_at = False, None
        logged.append("reopened")
    if data.due_at is not None:
        due = _check_due(data.due_at)
        if as_utc(row.due_at) != due:
            if row.is_done and data.is_done is not False:
                raise ConflictError("Нагадування вже виконано: спершу відкрий його знову")
            ensure_contactable(business)
            old = as_utc(row.due_at).isoformat()
            row.due_at = due
            activity.log(db, row.business_id, ActivityEntity.REMINDER, "rescheduled",
                         entity_id=row.id, field="due_at", old=old, new=due.isoformat())
    if data.text is not None and data.text != row.text:
        row.text = data.text
        logged.append("updated")
    if data.is_done is True and not row.is_done:
        row.is_done, row.done_at = True, now
        logged.append("done")
    for action in logged:
        activity.log(db, row.business_id, ActivityEntity.REMINDER, action, entity_id=row.id,
                     new=row.text)
    if db.dirty or db.new:
        row.updated_at = now
        touch(db, row.business_id)
        db.commit()
    return reminder_out(row)


def delete_reminder(db: Session, reminder_id: int) -> None:
    row, _ = _get(db, reminder_id)
    activity.log(db, row.business_id, ActivityEntity.REMINDER, "deleted", entity_id=row.id,
                 old=row.text)
    business_id = row.business_id
    db.delete(row)
    touch(db, business_id)
    db.commit()


# ---------- agenda ----------

def scope_bounds(scope: str, *, now: datetime, tz_offset: Optional[int],
                 days: int) -> list:
    """SQL conditions of an agenda scope (see the module docstring)."""
    _, tomorrow = day_bounds(now, tz_offset)
    if scope == "overdue":
        return [Reminder.is_done.is_(False), Reminder.due_at < now]
    if scope == "today":
        return [Reminder.is_done.is_(False), Reminder.due_at >= now, Reminder.due_at < tomorrow]
    if scope == "upcoming":
        return [Reminder.is_done.is_(False), Reminder.due_at >= tomorrow,
                Reminder.due_at < tomorrow + timedelta(days=days)]
    if scope == "done":
        return [Reminder.is_done.is_(True)]
    raise ValidationAppError("Невідомий розділ нагадувань")


def scope_counts(db: Session, *, now: datetime, tz_offset: Optional[int],
                 days: int) -> dict[str, int]:
    counts = {}
    for scope in SCOPES:
        counts[scope] = db.scalar(
            select(func.count(Reminder.id)).join(Business, Business.id == Reminder.business_id)
            .where(*live_conditions(), *scope_bounds(scope, now=now, tz_offset=tz_offset,
                                                     days=days))
        ) or 0
    return counts


def agenda(db: Session, *, scope: str, tz_offset: Optional[int], days: int = 7,
           limit: int = 50, offset: int = 0) -> AgendaResponse:
    if scope not in SCOPES:
        raise ValidationAppError("Невідомий розділ нагадувань")
    days = max(1, min(MAX_DAYS, days))
    now = utcnow()
    conditions = [*live_conditions(), *scope_bounds(scope, now=now, tz_offset=tz_offset,
                                                    days=days)]
    order = ((Reminder.done_at.desc(), Reminder.id.desc()) if scope == "done"
             else (Reminder.due_at, Reminder.id))
    total = db.scalar(select(func.count(Reminder.id))
                      .join(Business, Business.id == Reminder.business_id)
                      .where(*conditions)) or 0
    rows = db.execute(
        select(Reminder, Business).join(Business, Business.id == Reminder.business_id)
        .where(*conditions).order_by(*order).limit(limit).offset(offset)
    ).all()
    mains = main_contacts(db, list({business.id for _, business in rows}))
    items = []
    for reminder, business in rows:
        main = mains.get(business.id)
        items.append(AgendaItem(
            **reminder_out(reminder, now).model_dump(),
            lead=AgendaLead(
                id=business.id, name=business.name, city_name=business.city_name,
                crm_status=business.crm_status, priority=business.priority,
                main_contact=contact_out(main) if main else None,
            ),
        ))
    return AgendaResponse(
        scope=scope, items=items, total=total, limit=limit, offset=offset,
        counts=scope_counts(db, now=now, tz_offset=tz_offset, days=days),
    )
