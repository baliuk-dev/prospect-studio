"""Readiness, the public address and the stored settings of public demos (stage 11.6)."""
from typing import Optional

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.readiness import STAGE_11_6
from app.models import AppSetting
from app.schemas.publishing import PublishingSettings
from app.services import schema_guard

VERSION = "1.6.0"
WHAT = "публічні демо й відгуки клієнтів"
KEY = "publishing"


def ready(db: Session) -> bool:
    return schema_guard.is_ready(db, STAGE_11_6)


def ensure_ready(db: Session) -> None:
    schema_guard.ensure(db, STAGE_11_6, VERSION, WHAT)


def get_publishing_settings(db: Session) -> PublishingSettings:
    """app_settings "publishing" (works on any database version)."""
    try:
        row = db.get(AppSetting, KEY)
    except SQLAlchemyError:
        db.rollback()
        return PublishingSettings()
    if row is None or not isinstance(row.value, dict):
        return PublishingSettings()
    try:
        return PublishingSettings.model_validate(row.value)
    except ValidationError:
        return PublishingSettings()


def save_publishing_settings(db: Session, data: PublishingSettings) -> PublishingSettings:
    payload = data.model_dump()
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=payload))
    else:
        row.value = payload
    db.commit()
    return data


def local_address(settings: Settings) -> str:
    host = settings.public_demo_host
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{settings.public_demo_port}"


def public_base(db: Session, settings: Settings) -> tuple[str, str]:
    """(base address of the links, source): "env" (PUBLIC_DEMO_BASE_URL), "settings"
    (entered in the app, e.g. a quick tunnel address) or "local" (this computer only)."""
    if settings.public_demo_base_url:
        return settings.public_demo_base_url, "env"
    stored: Optional[str] = get_publishing_settings(db).base_url
    if stored:
        return stored, "settings"
    return local_address(settings), "local"


def page_url(base: str, token: str) -> str:
    return f"{base}/d/{token}/"
