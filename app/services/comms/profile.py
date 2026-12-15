"""The user's profile (name, company, contacts, signature) for {{my_*}} variables.

Stored in app_settings under "profile" (the table exists since stage 3, so the profile
works on any database version).
"""
import logging

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import AppSetting
from app.schemas.comms import Profile

logger = logging.getLogger(__name__)

KEY = "profile"


def get_profile(db: Session) -> Profile:
    try:
        row = db.get(AppSetting, KEY)
    except SQLAlchemyError:
        db.rollback()
        return Profile()
    if row is None or not isinstance(row.value, dict):
        return Profile()
    try:
        return Profile.model_validate(row.value)
    except ValidationError:
        logger.warning("The stored profile is invalid, using an empty one")
        return Profile()


def save_profile(db: Session, data: Profile) -> Profile:
    payload = data.model_dump()
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=payload))
    else:
        row.value = payload
    db.commit()
    return data
