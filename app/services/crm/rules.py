"""DO_NOT_CONTACT rules shared by status changes, reminders and merging.

A lead marked DO_NOT_CONTACT:
- is skipped by every bulk CRM action (status, priority, reminders);
- cannot get new reminders, and its open reminders cannot be rescheduled or reopened;
- has its open reminders closed when it gets the status (each closing is logged).
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.models import Business, Reminder
from app.models.crm import ActivityEntity, CrmStatus
from app.models.mixins import utcnow
from app.services.crm import activity

DNC_MESSAGE = "Бізнес позначено «Не контактувати»: нагадування для нього не плануються"


def ensure_contactable(business: Business) -> None:
    if business.crm_status == CrmStatus.DO_NOT_CONTACT:
        raise ConflictError(DNC_MESSAGE, code="do_not_contact")


def close_open_reminders(db: Session, business_id: int, *, actor: str = "user") -> int:
    now = utcnow()
    closed = 0
    for reminder in db.scalars(select(Reminder).where(
            Reminder.business_id == business_id, Reminder.is_done.is_(False))):
        reminder.is_done = True
        reminder.done_at = now
        reminder.updated_at = now
        activity.log(db, business_id, ActivityEntity.REMINDER, "closed_dnc",
                     entity_id=reminder.id, old=reminder.text, actor=actor)
        closed += 1
    if closed:
        db.flush()
    return closed
