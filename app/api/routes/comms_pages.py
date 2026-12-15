"""Settings pages of communications (stage 11.3): profile, message templates, arguments."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.leads_page import meta_json
from app.api.routes.pages import render
from app.database.session import get_db
from app.services.comms.common import VERSION, WHAT, ready
from app.services.schema_guard import upgrade_hint

router = APIRouter(include_in_schema=False)


def _context(db: Session) -> dict:
    ok = ready(db)
    return {"stage113": ok, "upgrade_hint": None if ok else upgrade_hint(VERSION, WHAT),
            "meta_json": meta_json(db)}


@router.get("/settings/profile", response_class=HTMLResponse, name="page_settings_profile")
def profile_page(request: Request, db: Session = Depends(get_db)):
    # UX sandbox: shown as «Мої дані» (section «Контакт із клієнтом»); URL and app_settings key unchanged
    return render(request, db, "settings_profile.html", "settings", "Мої дані",
                  tab="profile", **_context(db))


@router.get("/settings/templates", response_class=HTMLResponse,
            name="page_settings_templates")
def templates_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "settings_templates.html", "settings", "Шаблони повідомлень",
                  tab="templates", **_context(db))


@router.get("/settings/arguments", response_class=HTMLResponse,
            name="page_settings_arguments")
def arguments_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "settings_arguments.html", "settings", "Аргументи продажу",
                  tab="arguments", **_context(db))
