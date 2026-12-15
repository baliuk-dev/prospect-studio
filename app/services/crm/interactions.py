"""Interaction history with a lead: calls, messages, replies, agreements, notes.

Entries are only removed when a person deletes one. Editing the business or changing
its status never touches them.
"""
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationAppError
from app.models import Interaction
from app.models.communications import Direction
from app.models.crm import ActivityEntity
from app.models.mixins import utcnow
from app.schemas.crm import InteractionCreate, InteractionOut, InteractionUpdate
from app.services.comms import common as comms
from app.services.crm import activity, reminders
from app.services.crm.common import get_lead, touch
from app.services.crm.rules import ensure_contactable
from app.services.crm.timeutil import to_utc
from app.services.sequences import engine as sequence_engine
from app.workers.timeutil import as_utc

MAX_LIST = 500
# A record describes what already happened; plans are reminders. A small margin allows
# for a browser clock that is a little ahead.
FUTURE_MARGIN = timedelta(minutes=10)


def _occurred(value: datetime) -> datetime:
    occurred = to_utc(value)
    if occurred > utcnow() + FUTURE_MARGIN:
        raise ValidationAppError(
            "Запис про взаємодію не може бути в майбутньому: для планів створи нагадування"
        )
    return occurred


def interaction_out(row: Interaction, fields: Optional[dict] = None) -> InteractionOut:
    fields = fields or {}
    return InteractionOut(
        id=row.id, business_id=row.business_id, kind=row.kind, text=row.text,
        occurred_at=as_utc(row.occurred_at), created_at=as_utc(row.created_at),
        updated_at=as_utc(row.updated_at), channel=fields.get("channel"),
        direction=fields.get("direction"), outcome=fields.get("outcome"),
    )


def list_interactions(db: Session, business_id: int) -> list[InteractionOut]:
    """Chronological: oldest first (the UI can show newest first)."""
    rows = list(db.scalars(
        select(Interaction).where(Interaction.business_id == business_id)
        .order_by(Interaction.occurred_at, Interaction.id).limit(MAX_LIST)
    ))
    fields = comms.load_fields(db, [row.id for row in rows])
    return [interaction_out(row, fields.get(row.id)) for row in rows]


def _new_fields(db: Session, data, sent=None) -> dict:
    """Stage 11.3 fields of a request: {} when none is given (works on any database)."""
    names = comms.FIELDS if sent is None else [n for n in comms.FIELDS if n in sent]
    values = {name: getattr(data, name) for name in names}
    if sent is None:
        values = {name: value for name, value in values.items() if value is not None}
    if values:
        comms.ensure_ready(db)
    return values


def add_interaction(db: Session, business_id: int, data: InteractionCreate, *,
                    commit: bool = True) -> InteractionOut:
    business = get_lead(db, business_id)
    fields = _new_fields(db, data)
    if fields.get("direction") == Direction.OUTBOUND:
        ensure_contactable(business)  # "do not contact": no outgoing contact is recorded
    reminders.check_for_lead(db, business_id, data.close_reminder_ids)
    occurred: Optional[datetime] = _occurred(data.occurred_at) if data.occurred_at else utcnow()
    row = Interaction(business_id=business_id, kind=data.kind, text=data.text,
                      occurred_at=occurred)
    db.add(row)
    db.flush()
    comms.save_fields(db, row.id, fields)
    activity.log(db, business_id, ActivityEntity.INTERACTION, "created", entity_id=row.id,
                 field=row.kind, new=row.text)
    # stage 11.4: a reply stops the lead's sequence, an outgoing touch does its due step.
    sequence_engine.after_interaction(db, business_id, kind=row.kind,
                                      direction=fields.get("direction"),
                                      outcome=fields.get("outcome"))
    reminders.close_for_lead(db, business_id, data.close_reminder_ids)  # stage 12.1
    touch(db, business_id)
    if commit:
        db.commit()
    return interaction_out(row, fields)


def _get(db: Session, interaction_id: int) -> Interaction:
    row = db.get(Interaction, interaction_id)
    if row is None:
        raise NotFoundError("Запис не знайдено")
    get_lead(db, row.business_id)
    return row


def update_interaction(db: Session, interaction_id: int,
                       data: InteractionUpdate) -> InteractionOut:
    row = _get(db, interaction_id)
    fields = _new_fields(db, data, data.model_fields_set)
    current = comms.load_fields(db, [row.id]).get(row.id, {})
    fields = {name: value for name, value in fields.items() if current.get(name) != value}
    if fields.get("direction") == Direction.OUTBOUND:
        ensure_contactable(get_lead(db, row.business_id))
    changed = bool(fields)
    if fields:
        comms.save_fields(db, row.id, fields)
        current.update(fields)
    if data.kind is not None and data.kind != row.kind:
        row.kind, changed = data.kind, True
    if data.text is not None and data.text != row.text:
        row.text, changed = data.text, True
    if data.occurred_at is not None:
        occurred = _occurred(data.occurred_at)
        if as_utc(row.occurred_at) != occurred:
            row.occurred_at, changed = occurred, True
    if changed:
        row.updated_at = utcnow()
        activity.log(db, row.business_id, ActivityEntity.INTERACTION, "updated",
                     entity_id=row.id, field=row.kind, new=row.text)
        touch(db, row.business_id)
        db.commit()
    return interaction_out(row, current)


def delete_interaction(db: Session, interaction_id: int) -> None:
    row = _get(db, interaction_id)
    activity.log(db, row.business_id, ActivityEntity.INTERACTION, "deleted",
                 entity_id=row.id, field=row.kind, old=row.text)
    business_id = row.business_id
    db.delete(row)
    touch(db, business_id)
    db.commit()
