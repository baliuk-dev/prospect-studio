"""Pages of stage 11.5: "Пропозиції" — proposals, deals, the service catalog, the proposal
editor and the print version (A4, "Save as PDF" in the browser's print dialog).
"""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup
from sqlalchemy.orm import Session

from app.api.routes.demo_studio import request_origin
from app.api.routes.leads_page import meta_json as crm_meta_json
from app.api.routes.pages import render
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.core.templating import templates
from app.database.session import get_db
from app.models.sales import (
    Billing,
    Currency,
    DealStage,
    ItemKind,
    ProposalStatus,
    ServiceKind,
    TaxMode,
)
from app.services.comms.profile import get_profile
from app.services.demo_studio.designs import get_design
from app.services.demo_studio.spec import DESIGN_KEYS
from app.services.sales import proposals
from app.services.sales.common import VERSION, WHAT, ready
from app.services.sales.proposals import ACTION_LABELS
from app.services.sales.settings import get_sales_settings
from app.services.schema_guard import upgrade_hint

router = APIRouter(include_in_schema=False)


def _choices(labels: dict) -> list[dict]:
    return [{"key": key, "label": label} for key, label in labels.items()]


def sales_meta(db: Session) -> dict:
    ok = ready(db)
    return {
        "ready": ok,
        "hint": None if ok else upgrade_hint(VERSION, WHAT),
        "currencies": [{"key": c, "label": Currency.LABELS[c], "symbol": Currency.SYMBOLS[c]}
                       for c in Currency.ALL],
        "stages": [{"key": s, "label": DealStage.LABELS[s],
                    "probability": DealStage.PROBABILITY[s], "open": s in DealStage.OPEN}
                   for s in DealStage.ALL],
        "statuses": _choices(ProposalStatus.LABELS),
        "actions": ACTION_LABELS,
        "tax_modes": _choices(TaxMode.LABELS),
        "billing": _choices(Billing.LABELS),
        "item_kinds": _choices(ItemKind.LABELS),
        "service_kinds": _choices(ServiceKind.LABELS),
        "designs": [{"key": k, "label": get_design(k).label} for k in DESIGN_KEYS],
        "settings": get_sales_settings(db).model_dump(),
    }


def meta_json(db: Session) -> Markup:
    text = json.dumps(sales_meta(db), ensure_ascii=False).replace("<", "\\u003c")
    return Markup(text)


def _page(request: Request, db: Session, template: str, title: str, tab: str, **extra):
    ok = ready(db)
    return render(request, db, template, "proposals", title, tab=tab, stage115=ok,
                  upgrade_hint=None if ok else upgrade_hint(VERSION, WHAT),
                  sales_meta_json=meta_json(db), meta_json=crm_meta_json(db), **extra)


@router.get("/proposals", response_class=HTMLResponse, name="page_proposals")
def proposals_page(request: Request, db: Session = Depends(get_db)):
    return _page(request, db, "proposals.html", "Продажі", "proposals")


@router.get("/proposals/deals", response_class=HTMLResponse, name="page_deals")
def deals_page(request: Request, db: Session = Depends(get_db)):
    return _page(request, db, "deals.html", "Угоди", "deals")


@router.get("/proposals/services", response_class=HTMLResponse, name="page_services")
def services_page(request: Request, db: Session = Depends(get_db)):
    return _page(request, db, "services.html", "Послуги й пакети", "services")


@router.get("/proposals/{proposal_id}", response_class=HTMLResponse, name="page_proposal")
def proposal_page(proposal_id: int, request: Request, db: Session = Depends(get_db)):
    return _page(request, db, "proposal_editor.html", "Комерційна пропозиція", "proposals",
                 proposal_id=proposal_id)


@router.get("/proposals/{proposal_id}/print", response_class=HTMLResponse,
            name="page_proposal_print")
def proposal_print(proposal_id: int, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    if not ready(db):
        return HTMLResponse(f"<!doctype html><meta charset='utf-8'><title>Пропозиція</title>"
                            f"<p>{upgrade_hint(VERSION, WHAT)}</p>", status_code=503)
    try:
        proposal = proposals.get_proposal(db, proposal_id, settings=settings,
                                          origin=request_origin(request))
    except NotFoundError:
        return HTMLResponse("<!doctype html><meta charset='utf-8'><title>Не знайдено</title>"
                            "<p>Пропозицію не знайдено.</p>", status_code=404)
    context = {
        "p": proposal,
        "profile": get_profile(db),
        "app_name": settings.app_name,
        "one_time": [i for i in proposal.items if i.billing != Billing.MONTHLY],
        "monthly": [i for i in proposal.items if i.billing == Billing.MONTHLY],
        "draft": proposal.status == ProposalStatus.DRAFT,
    }
    response = templates.TemplateResponse(request, "proposal_print.html", context)
    response.headers["Cache-Control"] = "no-store"
    return response
