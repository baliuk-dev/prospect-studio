"""«Звіти» page (stage 8, «Excel & Reports» before 12.2) and the sales analytics page."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.leads_page import meta_json
from app.api.routes.pages import render
from app.database.session import get_db
from app.services.analytics.service import VERSION, WHAT, ready
from app.services.schema_guard import upgrade_hint

router = APIRouter(include_in_schema=False)


@router.get("/reports", response_class=HTMLResponse, name="page_reports")
def reports_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "reports.html", "reports", "Звіти",
                  meta_json=meta_json(db), tab="reports")


@router.get("/reports/analytics", response_class=HTMLResponse, name="page_analytics")
def analytics_page(request: Request, db: Session = Depends(get_db)):
    hint = None if ready(db) else upgrade_hint(VERSION, WHAT)
    return render(request, db, "analytics.html", "reports", "Аналітика продажів",
                  meta_json=meta_json(db), tab="analytics", analytics_hint=hint)
