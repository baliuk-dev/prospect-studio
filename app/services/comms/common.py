"""Schema readiness and the interaction fields of stage 11.3 (channel, direction, outcome).

The three columns are not mapped on the Interaction class (see app/models/crm.py): they
are read and written here with Core statements, and only when migration 0010 is applied.
"""
from typing import Iterable, Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database.readiness import STAGE_11_3
from app.models.crm import INTERACTIONS
from app.services import schema_guard

VERSION = "1.3.0"
WHAT = "шаблони повідомлень, аргументи, канали й результати взаємодій"
FIELDS = ("channel", "direction", "outcome")


def ready(db: Session) -> bool:
    return schema_guard.is_ready(db, STAGE_11_3)


def ensure_ready(db: Session) -> None:
    schema_guard.ensure(db, STAGE_11_3, VERSION, WHAT)


def load_fields(db: Session, ids: Iterable[int]) -> dict[int, dict[str, Optional[str]]]:
    """{interaction id: {channel, direction, outcome}}; empty before migration 0010."""
    ids = list(ids)
    if not ids or not ready(db):
        return {}
    result: dict[int, dict[str, Optional[str]]] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        for row in db.execute(select(INTERACTIONS.c.id, INTERACTIONS.c.channel,
                                     INTERACTIONS.c.direction, INTERACTIONS.c.outcome)
                              .where(INTERACTIONS.c.id.in_(chunk))):
            result[row.id] = {"channel": row.channel, "direction": row.direction,
                              "outcome": row.outcome}
    return result


def save_fields(db: Session, interaction_id: int, values: dict[str, Optional[str]]) -> None:
    values = {key: value for key, value in values.items() if key in FIELDS}
    if values:
        db.execute(update(INTERACTIONS).where(INTERACTIONS.c.id == interaction_id)
                   .values(**values))
