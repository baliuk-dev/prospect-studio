"""Lead scoring API (stage 11.1): rules (Settings → «Оцінка лідів»), status, recalculation,
the explanation of one lead's score."""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models import Business, Category
from app.schemas.scoring import (
    FactorInfo,
    NicheCategory,
    ScoreOut,
    ScoringRulesIn,
    ScoringRulesResponse,
    ScoringStatus,
)
from app.services.crm.common import get_lead, live_conditions
from app.services.scoring import rules as scoring_rules
from app.services.scoring import service
from app.services.scoring.engine import FACTORS, PENALTIES

router = APIRouter(prefix="/scoring", tags=["scoring"])

SYNC_LIMIT = 20000  # without the background thread (tests, WORKER off): at most this many


def _refresher(request: Request):
    refresher = getattr(request.app.state, "score_refresher", None)
    return refresher if refresher is not None and refresher.alive else None


def _status(request: Request, db: Session) -> ScoringStatus:
    refresher = _refresher(request)
    return service.status(
        db, running=bool(refresher and refresher.running), background=refresher is not None,
        last_run_at=refresher.last_run_at if refresher else None)


def _recalculate(request: Request, db: Session) -> None:
    refresher = _refresher(request)
    if refresher is not None:
        refresher.wake()
    else:
        service.refresh_stale(db, limit=SYNC_LIMIT)


def _response(request: Request, db: Session) -> ScoringRulesResponse:
    service.ensure_ready(db)
    rules = scoring_rules.load_rules(db)
    counts = dict(db.execute(select(Business.category_id, func.count(Business.id))
                             .where(*live_conditions()).group_by(Business.category_id)).all())
    categories = [
        NicheCategory(id=c.id, name=c.name_uk, is_active=c.is_active,
                      value=rules.niche_values.get(str(c.id)), leads=counts.get(c.id, 0))
        for c in db.scalars(select(Category).order_by(Category.sort_order, Category.name_uk))
    ]
    return ScoringRulesResponse(
        rules=rules,
        factors=[FactorInfo(key=k, label=scoring_rules.FACTOR_LABELS[k],
                            help=scoring_rules.FACTOR_HELP[k]) for k in FACTORS],
        penalties=[FactorInfo(key=k, label=scoring_rules.PENALTY_LABELS[k],
                              help=scoring_rules.PENALTY_HELP[k]) for k in PENALTIES],
        categories=categories, status=_status(request, db),
    )


@router.get("/rules", response_model=ScoringRulesResponse)
def read_rules(request: Request, db: Session = Depends(get_db)) -> ScoringRulesResponse:
    return _response(request, db)


@router.put("/rules", response_model=ScoringRulesResponse)
def save_rules(data: ScoringRulesIn, request: Request,
               db: Session = Depends(get_db)) -> ScoringRulesResponse:
    service.ensure_ready(db)
    known = {str(i) for i in db.scalars(select(Category.id))}
    data.niche_values = {k: v for k, v in data.niche_values.items() if k in known}
    scoring_rules.save_rules(db, data)
    _recalculate(request, db)
    return _response(request, db)


@router.post("/rules/reset", response_model=ScoringRulesResponse)
def reset_rules(request: Request, db: Session = Depends(get_db)) -> ScoringRulesResponse:
    service.ensure_ready(db)
    scoring_rules.reset_rules(db)
    _recalculate(request, db)
    return _response(request, db)


@router.get("/status", response_model=ScoringStatus)
def read_status(request: Request, db: Session = Depends(get_db)) -> ScoringStatus:
    return _status(request, db)


@router.post("/recalculate", response_model=ScoringStatus)
def recalculate(request: Request, db: Session = Depends(get_db)) -> ScoringStatus:
    service.ensure_ready(db)
    _recalculate(request, db)
    return _status(request, db)


@router.get("/leads/{business_id}", response_model=Optional[ScoreOut])
def lead_score(business_id: int, db: Session = Depends(get_db)) -> Optional[ScoreOut]:
    service.ensure_ready(db)
    get_lead(db, business_id)
    return service.score_detail(db, business_id)
