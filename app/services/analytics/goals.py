"""Monthly goals: app_settings "goals" (works on any database version)."""
import logging

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import AppSetting
from app.schemas.analytics import GoalSettings

logger = logging.getLogger(__name__)

KEY = "goals"


def get_goals(db: Session) -> GoalSettings:
    try:
        row = db.get(AppSetting, KEY)
    except SQLAlchemyError:
        db.rollback()
        return GoalSettings()
    if row is None or not isinstance(row.value, dict):
        return GoalSettings()
    try:
        return GoalSettings.model_validate(row.value)
    except ValidationError:
        logger.warning("The stored monthly goals are invalid, using none")
        return GoalSettings()


def save_goals(db: Session, data: GoalSettings) -> GoalSettings:
    row = db.get(AppSetting, KEY)
    value = data.model_dump()
    if row is None:
        db.add(AppSetting(key=KEY, value=value))
    else:
        row.value = value
    db.commit()
    return data
