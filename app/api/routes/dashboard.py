from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.dashboard import DashboardResponse
from app.services.crm.timeutil import MAX_OFFSET
from app.services.dashboard import build_dashboard

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=DashboardResponse)
def dashboard(
    tz_offset: Optional[int] = Query(default=None, ge=-MAX_OFFSET, le=MAX_OFFSET),
    db: Session = Depends(get_db),
) -> DashboardResponse:
    """tz_offset = the browser's Date.getTimezoneOffset(): "today" for reminders."""
    return build_dashboard(db, tz_offset=tz_offset)
