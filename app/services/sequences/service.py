"""Sequences: CRUD and statistics. Steps are always saved as a whole ordered list."""
from typing import Optional

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationAppError
from app.models import Category, MessageTemplate
from app.models.communications import TemplateChannel
from app.models.mixins import utcnow
from app.models.sequences import (
    EnrollmentStatus,
    Sequence,
    SequenceEnrollment,
    SequenceStep,
    StopReason,
)
from app.schemas.sequences import (
    EnrollmentList,
    SequenceIn,
    SequenceOut,
    SequenceStats,
    SequenceUpdate,
    StepIn,
)
from app.services.sequences.common import end_of_today, ensure_ready
from app.services.sequences.engine import (
    describe_many,
    reconcile,
    step_out,
    steps_of,
    template_names,
)
from app.workers.timeutil import as_utc


def _stats(db: Session, ids: list[int], *, tz_offset: Optional[int] = None
           ) -> dict[int, SequenceStats]:
    result = {sid: SequenceStats() for sid in ids}
    if not ids:
        return result
    horizon = end_of_today(utcnow(), tz_offset)
    rows = db.execute(
        select(SequenceEnrollment.sequence_id, SequenceEnrollment.status,
               func.count(SequenceEnrollment.id),
               func.sum(case((SequenceEnrollment.stop_reason == StopReason.REPLIED, 1),
                             else_=0)),
               func.sum(case(((SequenceEnrollment.status == EnrollmentStatus.ACTIVE)
                              & (SequenceEnrollment.next_due_at < horizon), 1), else_=0)))
        .where(SequenceEnrollment.sequence_id.in_(ids))
        .group_by(SequenceEnrollment.sequence_id, SequenceEnrollment.status))
    for sequence_id, status, count, replied, due in rows:
        stats = result[sequence_id]
        setattr(stats, status.lower(), count)
        stats.replied += replied or 0
        stats.due += due or 0
    return result


def _out(db: Session, sequences: list[Sequence], *, tz_offset: Optional[int] = None
         ) -> list[SequenceOut]:
    ids = [s.id for s in sequences]
    steps = steps_of(db, ids)
    names = template_names(db, (st.template_id for items in steps.values() for st in items))
    categories = dict(db.execute(select(Category.id, Category.name_uk).where(
        Category.id.in_({s.category_id for s in sequences if s.category_id}))).all())
    stats = _stats(db, ids, tz_offset=tz_offset)
    return [SequenceOut(
        id=s.id, name=s.name, description=s.description, category_id=s.category_id,
        category_name=categories.get(s.category_id), is_active=bool(s.is_active),
        stop_on_reply=bool(s.stop_on_reply), stop_statuses=list(s.stop_statuses or []),
        steps=[step_out(st, names) for st in steps[s.id]],
        total_days=sum(st.delay_days for st in steps[s.id]), stats=stats[s.id],
        created_at=as_utc(s.created_at), updated_at=as_utc(s.updated_at),
    ) for s in sequences]


def list_sequences(db: Session, *, tz_offset: Optional[int] = None) -> list[SequenceOut]:
    ensure_ready(db)
    reconcile(db)
    db.commit()
    rows = list(db.scalars(select(Sequence).order_by(Sequence.is_active.desc(),
                                                     func.lower(Sequence.name), Sequence.id)))
    return _out(db, rows, tz_offset=tz_offset)


def _get(db: Session, sequence_id: int) -> Sequence:
    ensure_ready(db)
    row = db.get(Sequence, sequence_id)
    if row is None:
        raise NotFoundError("Послідовність не знайдено")
    return row


def get_sequence(db: Session, sequence_id: int) -> SequenceOut:
    return _out(db, [_get(db, sequence_id)])[0]


def _check_category(db: Session, category_id: Optional[int]) -> None:
    if category_id is not None and db.get(Category, category_id) is None:
        raise ValidationAppError("Категорію не знайдено")


def _check_steps(db: Session, steps: list[StepIn]) -> None:
    ids = {step.template_id for step in steps if step.template_id is not None}
    templates = {t.id: t for t in db.scalars(select(MessageTemplate).where(
        MessageTemplate.id.in_(ids)))} if ids else {}
    for number, step in enumerate(steps, start=1):
        if step.template_id is None:
            continue
        template = templates.get(step.template_id)
        if template is None:
            raise ValidationAppError(f"Крок {number}: шаблон не знайдено")
        written = step.channel != "PHONE" and step.channel != "IN_PERSON"
        fits = (template.channel == step.channel
                or (template.channel == TemplateChannel.ANY and written))
        if not fits:
            raise ValidationAppError(f"Крок {number}: шаблон «{template.name}» для іншого каналу")


def _save_steps(db: Session, sequence_id: int, steps: list[StepIn]) -> None:
    db.execute(delete(SequenceStep).where(SequenceStep.sequence_id == sequence_id))
    db.flush()
    now = utcnow()
    for position, step in enumerate(steps):
        db.add(SequenceStep(sequence_id=sequence_id, position=position,
                            delay_days=step.delay_days, channel=step.channel,
                            template_id=step.template_id, title=step.title,
                            created_at=now, updated_at=now))


def create_sequence(db: Session, data: SequenceIn) -> SequenceOut:
    ensure_ready(db)
    _check_category(db, data.category_id)
    _check_steps(db, data.steps)
    row = Sequence(name=data.name, description=data.description, category_id=data.category_id,
                   is_active=data.is_active, stop_on_reply=data.stop_on_reply,
                   stop_statuses=sorted(set(data.stop_statuses)))
    db.add(row)
    db.flush()
    _save_steps(db, row.id, data.steps)
    db.commit()
    return get_sequence(db, row.id)


def update_sequence(db: Session, sequence_id: int, data: SequenceUpdate) -> SequenceOut:
    row = _get(db, sequence_id)
    fields = data.model_fields_set
    if "name" in fields and data.name is not None:
        row.name = data.name
    if "description" in fields:
        row.description = data.description
    if "category_id" in fields:
        _check_category(db, data.category_id)
        row.category_id = data.category_id
    if data.is_active is not None:
        row.is_active = data.is_active
    if data.stop_on_reply is not None:
        row.stop_on_reply = data.stop_on_reply
    if data.stop_statuses is not None:
        row.stop_statuses = sorted(set(data.stop_statuses))
    if data.steps is not None:
        _check_steps(db, data.steps)
        _save_steps(db, row.id, data.steps)
    row.updated_at = utcnow()
    db.flush()
    # New stop statuses / fewer steps apply to the enrollments right away.
    reconcile(db)
    db.commit()
    return get_sequence(db, row.id)


def delete_sequence(db: Session, sequence_id: int) -> None:
    row = _get(db, sequence_id)
    open_count = db.scalar(select(func.count(SequenceEnrollment.id)).where(
        SequenceEnrollment.sequence_id == row.id,
        SequenceEnrollment.status.in_(EnrollmentStatus.OPEN))) or 0
    if open_count:
        raise ValidationAppError(
            f"У послідовності {open_count} активних лідів: спершу зупини їх або вимкни "
            "послідовність", code="sequence_in_use")
    db.delete(row)
    db.commit()


def list_enrollments(db: Session, sequence_id: int, *, status: Optional[str] = None,
                     limit: int = 50, offset: int = 0, tz_offset: Optional[int] = None
                     ) -> EnrollmentList:
    _get(db, sequence_id)
    conditions = [SequenceEnrollment.sequence_id == sequence_id]
    if status == "OPEN":
        conditions.append(SequenceEnrollment.status.in_(EnrollmentStatus.OPEN))
    elif status:
        conditions.append(SequenceEnrollment.status == status)
    total = db.scalar(select(func.count(SequenceEnrollment.id)).where(*conditions)) or 0
    rows = list(db.scalars(select(SequenceEnrollment).where(*conditions)
                           .order_by(SequenceEnrollment.next_due_at.is_(None),
                                     SequenceEnrollment.next_due_at,
                                     SequenceEnrollment.id.desc())
                           .limit(limit).offset(offset)))
    return EnrollmentList(items=describe_many(db, rows, tz_offset=tz_offset, with_names=True),
                          total=total)
