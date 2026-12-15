"""Settings of the sales module (app_settings "sales"): exchange rates, defaults of a new
proposal. Stored as JSON in app_settings, so they work on any database version."""
import logging

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import AppSetting
from app.schemas.sales import SalesSettings

logger = logging.getLogger(__name__)

KEY = "sales"


def get_sales_settings(db: Session) -> SalesSettings:
    try:
        row = db.get(AppSetting, KEY)
    except SQLAlchemyError:
        db.rollback()
        return SalesSettings()
    if row is None or not isinstance(row.value, dict):
        return SalesSettings()
    try:
        return SalesSettings.model_validate(row.value)
    except ValidationError:
        logger.warning("The stored sales settings are invalid, using the defaults")
        return SalesSettings()


def save_sales_settings(db: Session, data: SalesSettings) -> SalesSettings:
    payload = data.model_dump()
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=payload))
    else:
        row.value = payload
    db.commit()
    return data
