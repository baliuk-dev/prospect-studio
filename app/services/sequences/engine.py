"""Enrollments: put leads into a sequence, do / skip / postpone steps, pause, stop.

Stop rules (checked by the CRM hooks right away and by reconcile() for every other path,
e.g. a merge or an old client of the API):
- the client replied (an inbound record, a "client reply" or an answered outcome) and the
  sequence has stop_on_reply;
- the CRM status became one of the sequence's stop_statuses;
- "do not contact" (always) or the lead was deleted / merged (always).

An outgoing touch recorded while the current step is due (today or overdue) counts as
doing that step. Nothing is ever sent: a step is a task for the person.
"""
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models import Business, MessageTemplate
from app.models.communications import Channel, Direction, Outcome
from app.models.crm import INTERACTIONS, ActivityEntity, CrmStatus, InteractionKind
from app.models.mixins import utcnow
from app.models.sequences import (
    EnrollmentStatus,
    Sequence,
    SequenceEnrollment,
    SequenceStep,
    StopReason,
)
from app.schemas.sequences import (
    EnrollmentOut,
    EnrollResult,
    LeadSequenceState,
    SequenceChoice,
    StepOut,
)
from app.services.crm import activity
from app.services.crm.common import get_lead
from app.services.sequences.common import due_after, end_of_today, ensure_ready, ready
from app.workers.timeutil import as_utc

HISTORY = 5


# ---------- reading ----------

def steps_of(db: Session, sequence_ids: Iterable[int]) -> dict[int, list[SequenceStep]]:
    ids = list(set(sequence_ids))
    result: dict[int, list[SequenceStep]] = {sid: [] for sid in ids}
    if not ids:
        return result
    for step in db.scalars(select(SequenceStep).where(SequenceStep.sequence_id.in_(ids))
                           .order_by(SequenceStep.sequence_id, SequenceStep.position)):
        result[step.sequence_id].append(step)
    return result


def template_names(db: Session, ids: Iterable[Optional[int]]) -> dict[int, str]:
    wanted = [i for i in set(ids) if i is not None]
    if not wanted:
        return {}
    return dict(db.execute(select(MessageTemplate.id, MessageTemplate.name)
                           .where(MessageTemplate.id.in_(wanted))).all())


def step_out(step: SequenceStep, names: dict[int, str]) -> StepOut:
    return StepOut(id=step.id, position=step.position, delay_days=step.delay_days,
                   channel=step.channel, channel_label=Channel.LABELS.get(step.channel,
                                                                          step.channel),
                   template_id=step.template_id, template_name=names.get(step.template_id),
                   title=step.title)


def enrollment_out(row: SequenceEnrollment, sequence: Sequence, steps: list[SequenceStep],
                   names: dict[int, str], *, now: datetime, horizon: datetime,
                   business_name: Optional[str] = None) -> EnrollmentOut:
    next_step = steps[row.step_index] if row.step_index < len(steps) else None
    due = as_utc(row.next_due_at)
    return EnrollmentOut(
        id=row.id, sequence_id=row.sequence_id, sequence_name=sequence.name,
        business_id=row.business_id, business_name=business_name, status=row.status,
        status_label=EnrollmentStatus.LABELS.get(row.status, row.status),
        step_index=row.step_index, steps_total=len(steps), steps_done=row.steps_done,
        next_step=step_out(next_step, names) if next_step is not None else None,
        next_due_at=due,
        is_due=bool(row.status == EnrollmentStatus.ACTIVE and due is not None
                    and due < horizon and next_step is not None),
        started_at=as_utc(row.started_at), paused_at=as_utc(row.paused_at),
        last_done_at=as_utc(row.last_done_at), finished_at=as_utc(row.finished_at),
        stop_reason=row.stop_reason,
        stop_reason_label=StopReason.LABELS.get(row.stop_reason) if row.stop_reason else None,
    )


def describe_many(db: Session, rows: list[SequenceEnrollment], *,
                  tz_offset: Optional[int] = None, with_names: bool = False
                  ) -> list[EnrollmentOut]:
    if not rows:
        return []
    now = utcnow()
    horizon = end_of_today(now, tz_offset)
    sequences = {s.id: s for s in db.scalars(select(Sequence).where(
        Sequence.id.in_({r.sequence_id for r in rows})))}
    steps = steps_of(db, sequences)
    names = template_names(db, (s.template_id for items in steps.values() for s in items))
    businesses = {}
    if with_names:
        businesses = dict(db.execute(select(Business.id, Business.name).where(
            Business.id.in_({r.business_id for r in rows}))).all())
    return [enrollment_out(r, sequences[r.sequence_id], steps[r.sequence_id], names, now=now,
                           horizon=horizon, business_name=businesses.get(r.business_id))
            for r in rows]


def open_enrollment(db: Session, business_id: int) -> Optional[SequenceEnrollment]:
    return db.scalar(select(SequenceEnrollment).where(
        SequenceEnrollment.business_id == business_id,
        SequenceEnrollment.status.in_(EnrollmentStatus.OPEN))
        .order_by(SequenceEnrollment.id.desc()).limit(1))


def lead_state(db: Session, business_id: int, *, tz_offset: Optional[int] = None
               ) -> LeadSequenceState:
    ensure_ready(db)
    business = get_lead(db, business_id)
    reconcile(db, business_ids=[business_id])
    db.commit()
    rows = list(db.scalars(select(SequenceEnrollment).where(
        SequenceEnrollment.business_id == business_id)
        .order_by(SequenceEnrollment.id.desc()).limit(HISTORY + 1)))
    described = describe_many(db, rows, tz_offset=tz_offset)
    current = next((item for item in described if item.status in EnrollmentStatus.OPEN), None)
    history = [item for item in described if item.status not in EnrollmentStatus.OPEN][:HISTORY]
    counts = dict(db.execute(select(SequenceStep.sequence_id, func.count(SequenceStep.id))
                             .group_by(SequenceStep.sequence_id)).all())
    choices = [SequenceChoice(id=s.id, name=s.name, steps=counts.get(s.id, 0),
                              category_id=s.category_id)
               for s in db.scalars(select(Sequence).where(Sequence.is_active.is_(True))
                                   .order_by(Sequence.name))
               if counts.get(s.id)]
    # The lead's niche first.
    choices.sort(key=lambda c: (c.category_id != business.category_id or c.category_id is None,
                                c.name.lower()))
    blocked = None
    if business.crm_status == CrmStatus.DO_NOT_CONTACT:
        blocked = "Бізнес просив не контактувати"
    elif current is not None:
        blocked = "Лід уже в послідовності"
    return LeadSequenceState(business_id=business_id, current=current, history=history,
                             sequences=choices, can_enroll=blocked is None,
                             blocked_reason=blocked)


# ---------- enrolling ----------

def _log(db: Session, row: SequenceEnrollment, action: str, *, new: Optional[str] = None,
         old: Optional[str] = None, actor: str = "user") -> None:
    activity.log(db, row.business_id, ActivityEntity.SEQUENCE, action, entity_id=row.id,
                 field="sequence", old=old, new=new, actor=actor)


def _active_sequence(db: Session, sequence_id: int) -> tuple[Sequence, list[SequenceStep]]:
    sequence = db.get(Sequence, sequence_id)
    if sequence is None:
        raise NotFoundError("Послідовність не знайдено")
    steps = steps_of(db, [sequence.id])[sequence.id]
    if not sequence.is_active:
        raise ValidationAppError("Послідовність вимкнена: увімкни її, щоб додавати лідів")
    if not steps:
        raise ValidationAppError("У послідовності немає кроків")
    return sequence, steps


def enroll(db: Session, sequence_id: int, business_ids: list[int]) -> EnrollResult:
    ensure_ready(db)
    sequence, steps = _active_sequence(db, sequence_id)
    ids = list(dict.fromkeys(business_ids))
    reconcile(db, business_ids=ids)
    hour = get_settings().sequence_step_hour
    now = utcnow()
    result = EnrollResult(enrolled=0)
    stop_statuses = set(sequence.stop_statuses or [])
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        leads = {b.id: b for b in db.scalars(select(Business).where(
            Business.id.in_(chunk), Business.is_deleted.is_(False),
            Business.merged_into_id.is_(None)))}
        busy = set(db.scalars(select(SequenceEnrollment.business_id).where(
            SequenceEnrollment.business_id.in_(chunk),
            SequenceEnrollment.status.in_(EnrollmentStatus.OPEN))))
        for business_id in chunk:
            lead = leads.get(business_id)
            if lead is None:
                result.skipped_missing += 1
            elif business_id in busy:
                result.skipped_open += 1
            elif lead.crm_status == CrmStatus.DO_NOT_CONTACT:
                result.skipped_dnc += 1
            elif lead.crm_status in stop_statuses:
                result.skipped_status += 1
            else:
                row = SequenceEnrollment(
                    sequence_id=sequence.id, business_id=business_id,
                    status=EnrollmentStatus.ACTIVE, step_index=0, steps_done=0,
                    next_due_at=due_after(now, steps[0].delay_days, hour), started_at=now)
                db.add(row)
                db.flush()
                _log(db, row, "enrolled", new=sequence.name)
                result.enrolled += 1
                result.enrollment_ids.append(row.id)
    db.commit()
    return result


# ---------- one enrollment ----------

def _get(db: Session, enrollment_id: int) -> SequenceEnrollment:
    ensure_ready(db)
    row = db.get(SequenceEnrollment, enrollment_id)
    if row is None:
        raise NotFoundError("Запис послідовності не знайдено")
    return row


def _sequence_and_steps(db: Session, row: SequenceEnrollment
                        ) -> tuple[Sequence, list[SequenceStep]]:
    sequence = db.get(Sequence, row.sequence_id)
    return sequence, steps_of(db, [row.sequence_id])[row.sequence_id]


def _claim(db: Session, row: SequenceEnrollment, expected_step: Optional[int],
           statuses: tuple[str, ...], values: dict, *, strict: bool = True) -> bool:
    """Conditional UPDATE: the step / status must still be what the person saw.

    strict: a mismatch rolls back and answers 409; otherwise (inside a CRM hook, where
    the caller's transaction must survive) it only returns False.
    """
    step = row.step_index if expected_step is None else expected_step
    result = db.execute(
        update(SequenceEnrollment)
        .where(SequenceEnrollment.id == row.id, SequenceEnrollment.step_index == step,
               SequenceEnrollment.status.in_(statuses))
        .values(updated_at=utcnow(), **values)
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        if not strict:
            return False
        db.rollback()
        raise ConflictError("Послідовність уже змінилася (інша вкладка?). Онови сторінку.",
                            code="conflict")
    db.expire(row)
    return True


def _step_label(sequence: Sequence, steps: list[SequenceStep], index: int) -> str:
    title = steps[index].title if index < len(steps) else "—"
    return f"«{sequence.name}», крок {index + 1} з {len(steps)}: {title}"


def advance(db: Session, row: SequenceEnrollment, *, skipped: bool = False,
            expected_step: Optional[int] = None, actor: str = "user",
            now: Optional[datetime] = None, strict: bool = True) -> bool:
    """Mark the current step done (or skipped) and schedule the next one."""
    now = now or utcnow()
    sequence, steps = _sequence_and_steps(db, row)
    index = row.step_index if expected_step is None else expected_step
    if row.status != EnrollmentStatus.ACTIVE or index != row.step_index:
        if not strict:
            return False
        if row.status != EnrollmentStatus.ACTIVE:
            raise ConflictError("Послідовність не активна", code="conflict")
        raise ConflictError("Цей крок уже виконано (інша вкладка?). Онови сторінку.",
                            code="conflict")
    label = _step_label(sequence, steps, index)
    following = index + 1
    values = {"step_index": following, "last_done_at": now,
              "steps_done": row.steps_done + (0 if skipped else 1)}
    if following >= len(steps):
        values.update(status=EnrollmentStatus.COMPLETED, finished_at=now, next_due_at=None)
    else:
        values["next_due_at"] = due_after(now, steps[following].delay_days,
                                          get_settings().sequence_step_hour)
    if not _claim(db, row, index, (EnrollmentStatus.ACTIVE,), values, strict=strict):
        return False
    _log(db, row, "step_skipped" if skipped else "step_done", new=label, actor=actor)
    if following >= len(steps):
        _log(db, row, "completed", new=sequence.name, actor=actor)
    return True


def act(db: Session, enrollment_id: int, action: str, *, expected_step: Optional[int] = None,
        days: int = 1, tz_offset: Optional[int] = None) -> EnrollmentOut:
    row = _get(db, enrollment_id)
    business = get_lead(db, row.business_id)
    sequence, steps = _sequence_and_steps(db, row)
    now = utcnow()
    if action in ("complete", "skip"):
        if business.crm_status == CrmStatus.DO_NOT_CONTACT:
            stop(db, row, StopReason.DNC)
            db.commit()
            raise ConflictError("Бізнес просив не контактувати: послідовність зупинено",
                                code="do_not_contact")
        advance(db, row, skipped=action == "skip", expected_step=expected_step, now=now)
    elif action == "postpone":
        if row.status != EnrollmentStatus.ACTIVE:
            raise ConflictError("Послідовність не активна", code="conflict")
        base = max(as_utc(row.next_due_at) or now, now)
        due = due_after(base, days, get_settings().sequence_step_hour)
        _claim(db, row, expected_step, (EnrollmentStatus.ACTIVE,), {"next_due_at": due})
        _log(db, row, "postponed", new=f"{_step_label(sequence, steps, row.step_index)} — "
             f"на {days} дн.")
    elif action == "pause":
        _claim(db, row, expected_step, (EnrollmentStatus.ACTIVE,),
               {"status": EnrollmentStatus.PAUSED, "paused_at": now})
        _log(db, row, "paused", new=sequence.name)
    elif action == "resume":
        if business.crm_status == CrmStatus.DO_NOT_CONTACT:
            raise ConflictError("Бізнес просив не контактувати", code="do_not_contact")
        if row.status != EnrollmentStatus.PAUSED:
            raise ConflictError("Послідовність не на паузі", code="conflict")
        # The pause does not eat the waiting time: the step keeps its remaining interval.
        due = as_utc(row.next_due_at) or now
        paused = as_utc(row.paused_at) or now
        due = max(due + (now - paused), now) if due > paused else now
        _claim(db, row, expected_step, (EnrollmentStatus.PAUSED,),
               {"status": EnrollmentStatus.ACTIVE, "paused_at": None, "next_due_at": due})
        _log(db, row, "resumed", new=sequence.name)
    elif action == "stop":
        if row.status not in EnrollmentStatus.OPEN:
            raise ConflictError("Послідовність уже завершена", code="conflict")
        stop(db, row, StopReason.MANUAL)
    else:
        raise ValidationAppError("Невідома дія")
    db.commit()
    db.refresh(row)
    return describe_many(db, [row], tz_offset=tz_offset, with_names=True)[0]


def stop(db: Session, row: SequenceEnrollment, reason: str, *, actor: str = "user") -> bool:
    if row.status not in EnrollmentStatus.OPEN:
        return False
    now = utcnow()
    result = db.execute(
        update(SequenceEnrollment)
        .where(SequenceEnrollment.id == row.id,
               SequenceEnrollment.status.in_(EnrollmentStatus.OPEN))
        .values(status=EnrollmentStatus.STOPPED, stop_reason=reason, finished_at=now,
                next_due_at=None, paused_at=None, updated_at=now)
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        return False
    sequence = db.get(Sequence, row.sequence_id)
    _log(db, row, "stopped", new=sequence.name if sequence else "—",
         old=StopReason.LABELS.get(reason, reason), actor=actor)
    db.expire(row)
    return True


# ---------- hooks (called inside the CRM transaction, never commit) ----------

def _open_rows(db: Session, business_id: int) -> list[SequenceEnrollment]:
    return list(db.scalars(select(SequenceEnrollment).where(
        SequenceEnrollment.business_id == business_id,
        SequenceEnrollment.status.in_(EnrollmentStatus.OPEN))))


def after_status_change(db: Session, business_id: int, new_status: str, *,
                        actor: str = "user") -> None:
    if not ready(db):
        return
    for row in _open_rows(db, business_id):
        if new_status == CrmStatus.DO_NOT_CONTACT:
            stop(db, row, StopReason.DNC, actor=actor)
            continue
        sequence = db.get(Sequence, row.sequence_id)
        if sequence is not None and new_status in (sequence.stop_statuses or []):
            stop(db, row, StopReason.STATUS, actor=actor)


def is_reply(kind: Optional[str], direction: Optional[str], outcome: Optional[str]) -> bool:
    return (kind == InteractionKind.CLIENT_REPLY or direction == Direction.INBOUND
            or outcome in Outcome.RESPONSES)


def after_interaction(db: Session, business_id: int, *, kind: Optional[str],
                      direction: Optional[str], outcome: Optional[str],
                      actor: str = "user") -> None:
    if not ready(db):
        return
    rows = _open_rows(db, business_id)
    if not rows:
        return
    now = utcnow()
    for row in rows:
        if outcome == Outcome.DO_NOT_CONTACT:
            stop(db, row, StopReason.DNC, actor=actor)
            continue
        sequence = db.get(Sequence, row.sequence_id)
        if is_reply(kind, direction, outcome) and (sequence is None or sequence.stop_on_reply):
            stop(db, row, StopReason.REPLIED, actor=actor)
            continue
        due = as_utc(row.next_due_at)
        if (direction == Direction.OUTBOUND and row.status == EnrollmentStatus.ACTIVE
                and due is not None and due < end_of_today(now)):
            advance(db, row, actor="sequence", now=now, strict=False)


# ---------- reconcile ----------

def reconcile(db: Session, *, business_ids: Optional[list[int]] = None) -> int:
    """Stop / complete open enrollments whose stop condition happened on another path."""
    if not ready(db):
        return 0
    query = (select(SequenceEnrollment, Business, Sequence)
             .join(Business, Business.id == SequenceEnrollment.business_id)
             .join(Sequence, Sequence.id == SequenceEnrollment.sequence_id)
             .where(SequenceEnrollment.status.in_(EnrollmentStatus.OPEN)))
    if business_ids is not None:
        if not business_ids:
            return 0
        query = query.where(SequenceEnrollment.business_id.in_(business_ids[:5000]))
    rows = db.execute(query).all()
    if not rows:
        return 0
    steps = {sid: len(items) for sid, items in steps_of(db, {s.id for _, _, s in rows}).items()}
    replies: dict[int, datetime] = {}
    ids = [row.business_id for row, _, _ in rows]
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        for business_id, latest in db.execute(
                select(INTERACTIONS.c.business_id, func.max(INTERACTIONS.c.occurred_at))
                .where(INTERACTIONS.c.business_id.in_(chunk),
                       or_(INTERACTIONS.c.kind == InteractionKind.CLIENT_REPLY,
                           INTERACTIONS.c.direction == Direction.INBOUND,
                           INTERACTIONS.c.outcome.in_(Outcome.RESPONSES)))
                .group_by(INTERACTIONS.c.business_id)):
            replies[business_id] = as_utc(latest)
    changed = 0
    now = utcnow()
    for row, business, sequence in rows:
        reason = None
        if business.is_deleted or business.merged_into_id is not None:
            reason = StopReason.DELETED
        elif business.crm_status == CrmStatus.DO_NOT_CONTACT:
            reason = StopReason.DNC
        elif business.crm_status in (sequence.stop_statuses or []):
            reason = StopReason.STATUS
        elif (sequence.stop_on_reply and row.business_id in replies
              and replies[row.business_id] >= as_utc(row.started_at) - timedelta(seconds=1)):
            reason = StopReason.REPLIED
        if reason is not None:
            changed += stop(db, row, reason, actor="sequence")
        elif row.step_index >= steps.get(sequence.id, 0):
            db.execute(update(SequenceEnrollment).where(SequenceEnrollment.id == row.id)
                       .values(status=EnrollmentStatus.COMPLETED, finished_at=now,
                               next_due_at=None, paused_at=None, updated_at=now)
                       .execution_options(synchronize_session=False))
            _log(db, row, "completed", new=sequence.name, actor="sequence")
            changed += 1
    return changed
