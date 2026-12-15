from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.settings import UiSettings
from app.services.settings_store import get_ui_settings, save_ui_settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/ui", response_model=UiSettings)
def read_ui_settings(db: Session = Depends(get_db)) -> UiSettings:
    return get_ui_settings(db)


@router.put("/ui", response_model=UiSettings)
def update_ui_settings(data: UiSettings, db: Session = Depends(get_db)) -> UiSettings:
    return save_ui_settings(db, data)

