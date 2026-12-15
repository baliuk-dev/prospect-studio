""""My day" (stage 11.4): one list of what to do today.

- overdue: open reminders whose time has passed, sequence steps due before today;
- today: reminders until the end of the local day, steps due today;

Stage 12.1: overdue and today are read separately, each with its own limit and real total
(many overdue reminders no longer hide today's ones); "show more" raises the limit.
- replies: the client wrote / called in the last REPLY_DAYS and nobody answered yet;
- hot: "hot" leads (score 11.1) that are new, without a plan (no reminder, no sequence).

Works on older databases too: what a missing migration would provide is left out.

Stage 12.3: opening "My day" only reads. The safety pass over open enrollments
(sequences.engine.reconcile: stop / complete what changed on another path) runs in the
background scan (notify.scanner.scan: the NotifyRunner thread, or the throttled scan of
the notifications API without the worker); the CRM hooks stop enrollments right away on
the usual paths. Each list gives its rows and its real total in one query (a window
count), the replies are found through the index instead of grouping every interaction.
"""
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models import Business, Reminder
from app.models.communications import Channel, Direction
from app.models.crm import (
    INTERACTIONS,
    ActivityEntity,
    ActivityLog,
    CrmStatus,
    InteractionKind,
)
from app.models.mixins import utcnow
from app.models.scoring import LeadScore, ScoreTier
from app.models.sequences import EnrollmentStatus, Sequence, SequenceEnrollment
from app.schemas.crm import AgendaLead
from app.schemas.sequences import TodayCounts, TodayItem, TodayLead, TodayOut
from app.services.comms.common import ready as comms_ready
from app.services.crm.common import live_conditions
from app.services.crm.contacts import contact_out, main_contacts
from app.services.crm.timeutil import day_bounds, server_tz_offset
from app.services.scoring.service import ready as scoring_ready
from app.services.sequences.common import ready as sequences_ready
from app.services.sequences.engine import steps_of
from app.workers.timeutil import as_utc

LIMIT = 100
MAX_LIMIT = 1000
REPLY_DAYS = 7
HOT_LIMIT = 10
TOUCH_KINDS = (InteractionKind.CALL, InteractionKind.MESSAGE, InteractionKind.MEETING)


def _lead(business: Business, mains: dict) -> AgendaLead:
    main = mains.get(business.id)
    return AgendaLead(id=business.id, name=business.name, city_name=business.city_name,
                      crm_status=business.crm_status, priority=business.priority,
                      main_contact=contact_out(main) if main else None)


def _reminders(db: Session, bounds: list, limit: int) -> tuple[list, int]:
    """(rows, total): one query, the total is a window count over every matching row."""
    conditions = [Reminder.is_done.is_(False), *bounds, *live_conditions()]
    rows = db.execute(select(Reminder, Business, func.count().over())
                      .join(Business, Business.id == Reminder.business_id)
                      .where(*conditions).order_by(Reminder.due_at, Reminder.id)
                      .limit(limit)).all()
    return [(reminder, business) for reminder, business, _ in rows], rows[0][2] if rows else 0


def _steps(db: Session, bounds: list, limit: int) -> tuple[list, int]:
    conditions = [SequenceEnrollment.status == EnrollmentStatus.ACTIVE, *bounds,
                  Business.crm_status != CrmStatus.DO_NOT_CONTACT, *live_conditions()]
    rows = db.execute(select(SequenceEnrollment, Business, Sequence, func.count().over())
                      .join(Business, Business.id == SequenceEnrollment.business_id)
                      .join(Sequence, Sequence.id == SequenceEnrollment.sequence_id)
                      .where(*conditions)
                      .order_by(SequenceEnrollment.next_due_at, SequenceEnrollment.id)
                      .limit(limit)).all()
    return [(row, business, sequence) for row, business, sequence, _ in rows], \
        rows[0][3] if rows else 0


def _touch_condition(with_fields: bool, table=INTERACTIONS):
    if not with_fields:
        return table.c.kind.in_(TOUCH_KINDS)
    return or_(table.c.direction == Direction.OUTBOUND,
               and_(table.c.direction.is_(None), table.c.kind.in_(TOUCH_KINDS)))


def _reply_condition(with_fields: bool):
    if not with_fields:
        return INTERACTIONS.c.kind == InteractionKind.CLIENT_REPLY
    return or_(INTERACTIONS.c.kind == InteractionKind.CLIENT_REPLY,
               INTERACTIONS.c.direction == Direction.INBOUND)


def _replies(db: Session, now: datetime, with_fields: bool) -> tuple[list, int]:
    """Leads whose client wrote / called in the last REPLY_DAYS with no touch since.

    Stage 12.3: "no touch at or after the reply" is a NOT EXISTS through the
    (business_id, occurred_at) index of the replied leads only (the same leads as
    "the latest touch is older than the reply", without grouping every interaction)."""
    replied = (select(INTERACTIONS.c.business_id.label("business_id"),
                      func.max(INTERACTIONS.c.occurred_at).label("replied_at"))
               .where(_reply_condition(with_fields),
                      INTERACTIONS.c.occurred_at >= now - timedelta(days=REPLY_DAYS))
               .group_by(INTERACTIONS.c.business_id).subquery())
    touch = aliased(INTERACTIONS)
    touched_since = (select(touch.c.id)
                     .where(touch.c.business_id == replied.c.business_id,
                            touch.c.occurred_at >= replied.c.replied_at,
                            _touch_condition(with_fields, touch))
                     .exists())
    rows = db.execute(
        select(Business, replied.c.replied_at, func.count().over())
        .join(replied, replied.c.business_id == Business.id)
        .where(Business.crm_status.not_in((CrmStatus.DO_NOT_CONTACT, CrmStatus.REJECTED)),
               *live_conditions(), ~touched_since)
        .order_by(replied.c.replied_at.desc(), Business.id).limit(20)).all()
    return [(business, at) for business, at, _ in rows], rows[0][2] if rows else 0


def _hot(db: Session, with_sequences: bool) -> tuple[list, int]:
    # Stage 12.3: likely() keeps SQLite from walking every lead through the is_deleted
    # index; it starts from the few HOT scores instead (100k leads: 0.2 s -> 0.01 s).
    conditions = [LeadScore.tier == ScoreTier.HOT,
                  Business.crm_status.in_((CrmStatus.NEW, CrmStatus.TO_CONTACT)),
                  func.likely(Business.is_deleted.is_(False)), Business.merged_into_id.is_(None),
                  ~exists().where(Reminder.business_id == Business.id,
                                  Reminder.is_done.is_(False))]
    if with_sequences:
        conditions.append(~exists().where(
            SequenceEnrollment.business_id == Business.id,
            SequenceEnrollment.status.in_(EnrollmentStatus.OPEN)))
    rows = db.execute(
        select(Business, LeadScore.score, func.count().over())
        .join(LeadScore, LeadScore.business_id == Business.id).where(*conditions)
        .order_by(LeadScore.score.desc(), Business.id).limit(HOT_LIMIT)).all()
    return [(business, score) for business, score, _ in rows], rows[0][2] if rows else 0


def _clamp(value: Optional[int], default: int) -> int:
    return max(1, min(MAX_LIMIT, value or default))


def my_day(db: Session, *, tz_offset: Optional[int] = None, limit: int = LIMIT,
           overdue_limit: Optional[int] = None, today_limit: Optional[int] = None) -> TodayOut:
    now = utcnow()
    start, tomorrow = day_bounds(now, tz_offset)
    limit = _clamp(limit, LIMIT)
    overdue_limit, today_limit = _clamp(overdue_limit, limit), _clamp(today_limit, limit)
    with_sequences = sequences_ready(db)
    with_fields = comms_ready(db)
    with_scores = scoring_ready(db)

    # Reminders: overdue = the time has passed (as in «Заплановані дії»), today = until the
    # end of the local day. Steps: overdue = due before today.
    late_rows, late_total = _reminders(db, [Reminder.due_at < now], overdue_limit)
    soon_rows, soon_total = _reminders(
        db, [Reminder.due_at >= now, Reminder.due_at < tomorrow], today_limit)
    if with_sequences:
        late_steps, late_steps_total = _steps(
            db, [SequenceEnrollment.next_due_at < start], overdue_limit)
        soon_steps, soon_steps_total = _steps(
            db, [SequenceEnrollment.next_due_at >= start,
                 SequenceEnrollment.next_due_at < tomorrow], today_limit)
    else:
        late_steps, late_steps_total, soon_steps, soon_steps_total = [], 0, [], 0
    reminder_rows = [*late_rows, *soon_rows]
    step_rows = [*late_steps, *soon_steps]
    reply_rows, reply_total = _replies(db, now, with_fields)
    hot_rows, hot_total = _hot(db, with_sequences) if with_scores else ([], 0)

    ids = ([b.id for _, b in reminder_rows] + [b.id for _, b, _ in step_rows]
           + [b.id for b, _ in reply_rows] + [b.id for b, _ in hot_rows])
    mains = main_contacts(db, list(set(ids)))

    overdue, today = [], []
    for reminder, business in reminder_rows:
        due = as_utc(reminder.due_at)
        item = TodayItem(type="reminder", id=reminder.id, due_at=due, overdue=due < now,
                         title=reminder.text, lead=_lead(business, mains))
        (overdue if item.overdue else today).append(item)
    steps = steps_of(db, {row.sequence_id for row, _, _ in step_rows})
    for row, business, sequence in step_rows:
        items = steps[row.sequence_id]
        if row.step_index >= len(items):
            continue
        step = items[row.step_index]
        due = as_utc(row.next_due_at)
        item = TodayItem(
            type="step", id=row.id, due_at=due, overdue=due < start, title=step.title,
            detail=f"«{sequence.name}», крок {row.step_index + 1} з {len(items)}",
            lead=_lead(business, mains), channel=step.channel,
            channel_label=Channel.LABELS.get(step.channel, step.channel),
            template_id=step.template_id, sequence_id=sequence.id, sequence_name=sequence.name,
            step_index=row.step_index, steps_total=len(items))
        (overdue if item.overdue else today).append(item)
    overdue.sort(key=lambda i: i.due_at)
    today.sort(key=lambda i: i.due_at)
    overdue, today = overdue[:overdue_limit], today[:today_limit]

    touches = db.scalar(select(func.count(INTERACTIONS.c.id)).where(
        _touch_condition(with_fields), INTERACTIONS.c.occurred_at >= start,
        INTERACTIONS.c.occurred_at < tomorrow)) or 0
    done_actions = [and_(ActivityLog.entity_type == ActivityEntity.REMINDER,
                         ActivityLog.action == "done")]
    if with_sequences:
        done_actions.append(and_(ActivityLog.entity_type == ActivityEntity.SEQUENCE,
                                 ActivityLog.action == "step_done"))
    done = db.scalar(select(func.count(ActivityLog.id)).where(
        or_(*done_actions), ActivityLog.created_at >= start,
        ActivityLog.created_at < tomorrow)) or 0

    offset = server_tz_offset(now) if tz_offset is None else tz_offset
    local_date = (now - timedelta(minutes=offset)).date().isoformat()
    counts = TodayCounts(
        overdue=late_total + late_steps_total, today=soon_total + soon_steps_total,
        steps=late_steps_total + soon_steps_total, reminders=late_total + soon_total,
        hot=hot_total, replies=reply_total, touches_today=touches, done_today=done)
    return TodayOut(
        date=local_date, counts=counts, overdue=overdue, today=today,
        replies=[TodayLead(lead=_lead(b, mains), at=as_utc(at), reason="Клієнт відповів")
                 for b, at in reply_rows],
        hot=[TodayLead(lead=_lead(b, mains), score=score, tier=ScoreTier.HOT,
                       reason="Гарячий лід без запланованого контакту")
             for b, score in hot_rows],
        limit=limit, overdue_limit=overdue_limit, today_limit=today_limit,
        stage11=with_sequences)
