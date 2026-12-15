"""«Позначити надісланою» with the follow-up (stage 12.4).

The person sends a proposal themselves (e-mail, a messenger); the app only records it.
On confirmation, in the same transaction as the status change (SENT):
- the sending is written to the CRM history (an OUTBOUND interaction, outcome SENT, the
  channel if the person named it, the proposal number in the text);
- a reminder in FOLLOW_UP_OPTIONS days (10:00 local time) is planned through the existing
  reminders, unless the lead already has an open reminder within WINDOW_DAYS — then no
  second one is created and the existing one is shown;
- the activity log links both to the proposal (entity "proposal", action "follow_up").
Nothing is sent anywhere.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Business, Reminder
from app.models.communications import Channel, Direction, Outcome
from app.models.crm import ActivityEntity, CrmStatus, InteractionKind
from app.models.mixins import utcnow
from app.schemas.crm import InteractionCreate, ReminderCreate
from app.schemas.workflow import SendPreviewOut, SentFollowUpOut
from app.services.comms import links
from app.services.crm import activity, interactions, reminders
from app.services.crm.contacts import list_contacts
from app.services.crm.timeutil import day_bounds, server_tz_offset

FOLLOW_UP_OPTIONS = (3, 7)
DEFAULT_FOLLOW_UP = 3
WINDOW_DAYS = 7
REMIND_HOUR = 10  # local time of the planned reminder


def due_after(now: datetime, days: int, tz_offset: Optional[int]) -> datetime:
    """`days` local days after now at REMIND_HOUR:00 local time, in UTC."""
    offset = server_tz_offset(now) if tz_offset is None else tz_offset
    shift = timedelta(minutes=offset)
    local = now.astimezone(timezone.utc) - shift
    target = (local + timedelta(days=days)).replace(hour=REMIND_HOUR, minute=0, second=0,
                                                    microsecond=0)
    return (target + shift).replace(tzinfo=timezone.utc)


def open_follow_up(db: Session, business_id: int, *, now: Optional[datetime] = None,
                   tz_offset: Optional[int] = None) -> Optional[Reminder]:
    """The lead's earliest open reminder from today until WINDOW_DAYS ahead."""
    now = now or utcnow()
    start, _ = day_bounds(now, tz_offset)
    return db.scalar(select(Reminder).where(
        Reminder.business_id == business_id, Reminder.is_done.is_(False),
        Reminder.due_at >= start, Reminder.due_at <= now + timedelta(days=WINDOW_DAYS))
        .order_by(Reminder.due_at, Reminder.id).limit(1))


def reminder_text(number: str) -> str:
    return f"Нагадати про {number}: чи переглянув клієнт пропозицію"


def preview(db: Session, row, business: Optional[Business], *,
            tz_offset: Optional[int], has_items: bool = True) -> SendPreviewOut:
    from app.models.sales import ProposalStatus

    blocked = None
    if business is None:
        blocked = "Лід не знайдено"
    elif business.crm_status == CrmStatus.DO_NOT_CONTACT:
        blocked = "Бізнес просив не контактувати: пропозицію не можна надіслати"
    elif ProposalStatus.SENT not in ProposalStatus.TRANSITIONS.get(row.status, ()):
        blocked = (f"Пропозиція має статус «{ProposalStatus.LABELS.get(row.status, row.status)}»:"
                   " її не можна позначити надісланою")
    elif not has_items:
        blocked = "Додай хоча б одну позицію, перш ніж надсилати"
    existing = open_follow_up(db, row.business_id, tz_offset=tz_offset) \
        if business is not None else None
    channels: list[str] = []
    if business is not None:
        available = links.available(list_contacts(db, business.id))
        channels = [c for c in Channel.ALL if c in available and c != Channel.PHONE]
    return SendPreviewOut(
        proposal_id=row.id, number=row.number, status=row.status, can_send=blocked is None,
        blocked_reason=blocked,
        existing_reminder=reminders.reminder_out(existing) if existing is not None else None,
        follow_up_options=list(FOLLOW_UP_OPTIONS),
        default_follow_up=None if existing is not None else DEFAULT_FOLLOW_UP,
        window_days=WINDOW_DAYS, channels=channels)


def record_sent(db: Session, row, *, record_interaction: bool, follow_up_days: Optional[int],
                channel: Optional[str], tz_offset: Optional[int],
                total_label: str) -> SentFollowUpOut:
    """The CRM part of «Позначити надісланою» (no commit: the caller commits)."""
    from app.services.comms.outreach import kind_for

    out = SentFollowUpOut()
    now = utcnow()
    if record_interaction:
        text = f"Надіслано комерційну пропозицію {row.number} «{row.title}» · {total_label}"
        if channel:
            text = f"{Channel.LABELS.get(channel, channel)}: {text}"
        out.interaction = interactions.add_interaction(db, row.business_id, InteractionCreate(
            kind=kind_for(channel, Direction.OUTBOUND) if channel else InteractionKind.MESSAGE,
            text=text[:5000], occurred_at=now, channel=channel, direction=Direction.OUTBOUND,
            outcome=Outcome.SENT), commit=False)
    if follow_up_days:
        existing = open_follow_up(db, row.business_id, now=now, tz_offset=tz_offset)
        if existing is not None:
            out.reminder, out.reminder_existing = reminders.reminder_out(existing, now), True
        else:
            out.reminder = reminders.add_reminder(db, row.business_id, ReminderCreate(
                due_at=due_after(now, follow_up_days, tz_offset),
                text=reminder_text(row.number)), commit=False)
    if out.interaction is not None or out.reminder is not None:
        reminder = None
        if out.reminder is not None:
            reminder = f"{'reminder_kept' if out.reminder_existing else 'reminder'}:" \
                       f"{out.reminder.id}"
        activity.log(db, row.business_id, ActivityEntity.PROPOSAL, "follow_up",
                     entity_id=row.id, field=row.number,
                     old=f"interaction:{out.interaction.id}" if out.interaction else None,
                     new=reminder)
    return out
