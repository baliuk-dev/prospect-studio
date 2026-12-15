"""Sales analytics API (stage 11.6): GET /api/analytics with the lead filters and the
period of the reports; the monthly goals live in app_settings "goals"."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.routes.crm import lead_filters
from app.api.routes.reports import report_period
from app.database.session import get_db
from app.schemas.analytics import AnalyticsOut, GoalSettings
from app.services.analytics.goals import get_goals, save_goals
from app.services.analytics.service import build_analytics
from app.services.crm.leads import LeadFilters, ensure_filters_ready
from app.services.reports.period import Period

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("", response_model=AnalyticsOut)
def get_analytics(filters: LeadFilters = Depends(lead_filters),
                  period: Period = Depends(report_period),
                  db: Session = Depends(get_db)) -> AnalyticsOut:
    ensure_filters_ready(db, filters)
    return build_analytics(db, filters, period)


@router.get("/goals", response_model=GoalSettings)
def read_goals(db: Session = Depends(get_db)) -> GoalSettings:
    return get_goals(db)


@router.put("/goals", response_model=GoalSettings)
def write_goals(payload: GoalSettings, db: Session = Depends(get_db)) -> GoalSettings:
    return save_goals(db, payload)
