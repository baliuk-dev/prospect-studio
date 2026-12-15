"""Demo Studio pages (stage 9): the list of demo sites and the editor of one demo."""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.leads_page import meta_json
from app.api.routes.pages import render
from app.database.session import get_db
from app.services.demo_studio.ownership import demo_tables_ready
from app.services.demo_studio.service import UPGRADE_HINT
from app.services.publishing.common import VERSION as PUBLISHING_VERSION
from app.services.publishing.common import WHAT as PUBLISHING_WHAT
from app.services.publishing.common import ready as publishing_ready
from app.services.schema_guard import upgrade_hint

router = APIRouter(include_in_schema=False)


@router.get("/demo-studio", response_class=HTMLResponse, name="page_demo_studio")
def demo_studio_page(request: Request,
                     business_id: Optional[int] = Query(default=None, ge=1),
                     db: Session = Depends(get_db)):
    """The list of demo sites. ?business_id=N opens the create dialog for that business
    (the "Створити демо-сайт" button of the lead card)."""
    return render(request, db, "demo_studio.html", "demo_studio", "Demo Studio",
                  meta_json=meta_json(db), schema_ready=demo_tables_ready(db),
                  upgrade_hint=UPGRADE_HINT, business_id=business_id, tab="demos")


@router.get("/demo-studio/public", response_class=HTMLResponse, name="page_demo_public")
def demo_public_page(request: Request, db: Session = Depends(get_db)):
    """Stage 11.6: published pages, the public server and client feedback for review."""
    ready = publishing_ready(db)
    return render(request, db, "demo_public.html", "demo_studio",
                  "Публічні сторінки й відгуки", meta_json=meta_json(db), tab="public",
                  publishing_ready=ready,
                  publishing_hint=None if ready else upgrade_hint(PUBLISHING_VERSION,
                                                                  PUBLISHING_WHAT))


@router.get("/demo-studio/{demo_id}", response_class=HTMLResponse, name="page_demo_editor")
def demo_editor_page(demo_id: int, request: Request, db: Session = Depends(get_db)):
    """The editor: the page loads the demo itself (a missing one is shown there)."""
    return render(request, db, "demo_editor.html", "demo_studio", "Demo Studio",
                  meta_json=meta_json(db), schema_ready=demo_tables_ready(db),
                  upgrade_hint=UPGRADE_HINT, demo_id=demo_id)
