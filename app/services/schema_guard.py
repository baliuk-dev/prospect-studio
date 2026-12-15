"""One guard for the features of stage 11.2+: the tables of a migration must exist.

The app keeps working on an older database (run.bat upgrades it on every start); a new
feature then answers 503 schema_outdated with the command that upgrades the database.
"""
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database.readiness import tables_ready

UPGRADE_COMMAND = ".\\.venv\\Scripts\\python.exe -m alembic upgrade head"


class SchemaOutdatedError(AppError):
    status_code = 503
    code = "schema_outdated"


def upgrade_hint(version: str, what: str) -> str:
    return (f"База даних не оновлена до версії {version} (немає таблиць: {what}). "
            f"Виконай: {UPGRADE_COMMAND}")


def is_ready(db: Session, tables: tuple[str, ...]) -> bool:
    try:
        return tables_ready(db, tables)
    except SQLAlchemyError:
        db.rollback()
        return False


def ensure(db: Session, tables: tuple[str, ...], version: str, what: str) -> None:
    if not is_ready(db, tables):
        raise SchemaOutdatedError(upgrade_hint(version, what))
