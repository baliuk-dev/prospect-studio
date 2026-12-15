"""Pages of stage 11.4: "My day" (/today) and Leads -> "Sequences" (/leads/sequences).

Registered before the lead card route, so /leads/sequences is not taken for a lead id.
"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.leads_page import meta_json
from app.api.routes.pages import render
from app.core.config import get_settings
from app.database.session import get_db
from app.services.schema_guard import upgrade_hint
from app.services.sequences.common import VERSION, WHAT, ready

router = APIRouter(include_in_schema=False)


def _context(db: Session) -> dict:
    ok = ready(db)
    return {"stage114": ok, "upgrade_hint": None if ok else upgrade_hint(VERSION, WHAT),
            "meta_json": meta_json(db), "sequence_step_hour": get_settings().sequence_step_hour}


@router.get("/today", response_class=HTMLResponse, name="page_today")
def today_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "today.html", "today", "Мій день", **_context(db))


@router.get("/leads/sequences", response_class=HTMLResponse, name="page_sequences")
def sequences_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "sequences.html", "leads", "Послідовності", tab="sequences",
                  **_context(db))
