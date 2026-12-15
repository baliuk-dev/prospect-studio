"""Persistence of UI settings in the app_settings table."""
import logging

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import AppSetting
from app.schemas.settings import UiSettings

logger = logging.getLogger(__name__)

UI_KEY = "ui"


def get_ui_settings(db: Session) -> UiSettings:
    """Stored UI settings; defaults if nothing is stored or the database is not ready."""
    try:
        row = db.get(AppSetting, UI_KEY)
    except SQLAlchemyError:
        logger.warning("UI settings are unavailable (are migrations applied?)")
        db.rollback()
        return UiSettings()

    if row is None or not isinstance(row.value, dict):
        return UiSettings()
    try:
        return UiSettings.model_validate(row.value)
    except ValidationError:
        logger.warning("Stored UI settings are invalid, using defaults")
        return UiSettings()


def save_ui_settings(db: Session, data: UiSettings) -> UiSettings:
    payload = data.model_dump()
    row = db.get(AppSetting, UI_KEY)
    if row is None:
        db.add(AppSetting(key=UI_KEY, value=payload))
    else:
        row.value = payload
    db.commit()
    return data

