"""Pages of search automation (stage 11.2): campaigns, market coverage, lead import.

Registered before the lead card route, so /leads/import is not taken for a lead id.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.pages import render
from app.core.config import get_settings
from app.database.readiness import STAGE_11_2
from app.database.session import get_db
from app.services.campaigns.service import WHAT
from app.services.schema_guard import is_ready, upgrade_hint

router = APIRouter(include_in_schema=False)


def _context(db: Session) -> dict:
    ready = is_ready(db, STAGE_11_2)
    return {"stage112": ready, "upgrade_hint": None if ready else upgrade_hint("1.2.0", WHAT)}


@router.get("/lead-finder/campaigns", response_class=HTMLResponse, name="page_campaigns")
def campaigns_page(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    return render(request, db, "campaigns.html", "lead_finder", "Кампанії пошуку",
                  tab="campaigns", worker_enabled=settings.worker_enabled,
                  background=settings.worker_enabled and settings.campaigns_background,
                  max_units=settings.discovery_max_units, **_context(db))


@router.get("/lead-finder/coverage", response_class=HTMLResponse, name="page_coverage")
def coverage_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "coverage.html", "lead_finder", "Покриття ринку",
                  tab="coverage", **_context(db))


@router.get("/leads/import", response_class=HTMLResponse, name="page_leads_import")
def import_page(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    return render(request, db, "import.html", "leads", "Імпорт лідів", tab="import",
                  max_mb=settings.import_max_mb, max_rows=settings.import_max_rows,
                  **_context(db))
