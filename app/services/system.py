"""Low-level system facts shared by the health endpoint and the dashboard."""
import logging
from pathlib import Path
from typing import Optional

from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def migration_state(db: Session) -> tuple[str, Optional[str]]:
    """Return ("applied" | "not_applied" | "unknown", current revision)."""
    try:
        if not inspect(db.get_bind()).has_table("alembic_version"):
            return "not_applied", None
        revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    except SQLAlchemyError:
        logger.exception("Could not read the migration state")
        db.rollback()
        return "unknown", None
    if revision:
        return "applied", revision
    return "not_applied", None


def database_size_bytes(database_url: str) -> Optional[int]:
    """Size of the SQLite file, or None for other databases."""
    url = make_url(database_url)
    if not url.drivername.startswith("sqlite") or url.database in (None, "", ":memory:"):
        return None
    try:
        return Path(url.database).stat().st_size
    except OSError:
        return None

