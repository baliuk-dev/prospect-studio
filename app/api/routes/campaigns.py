"""Search automation API (stage 11.2): campaigns, their runs and market coverage."""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.automation import (
    CampaignCreate,
    CampaignDetail,
    CampaignOut,
    CampaignUpdate,
    CoverageMatrix,
    RunOut,
)
from app.services.campaigns import coverage
from app.services.campaigns import service as campaigns
from app.services.campaigns.views import campaign_detail, campaign_out, run_out

router = APIRouter(tags=["campaigns"])


def _wake(request: Request) -> None:
    runner = getattr(request.app.state, "campaign_runner", None)
    if runner is not None:
        runner.wake()


@router.get("/campaigns", response_model=list[CampaignOut])
def list_campaigns(db: Session = Depends(get_db)) -> list[CampaignOut]:
    return [campaign_out(db, c) for c in campaigns.list_campaigns(db)]


@router.post("/campaigns", response_model=CampaignDetail, status_code=201)
def create_campaign(data: CampaignCreate, request: Request,
                    db: Session = Depends(get_db)) -> CampaignDetail:
    campaign = campaigns.create_campaign(db, data)
    _wake(request)
    return campaign_detail(db, campaign)


@router.get("/campaigns/{campaign_id}", response_model=CampaignDetail)
def get_campaign(campaign_id: int, db: Session = Depends(get_db)) -> CampaignDetail:
    return campaign_detail(db, campaigns.get_campaign(db, campaign_id))


@router.patch("/campaigns/{campaign_id}", response_model=CampaignDetail)
def update_campaign(campaign_id: int, data: CampaignUpdate,
                    db: Session = Depends(get_db)) -> CampaignDetail:
    return campaign_detail(db, campaigns.update_campaign(db, campaign_id, data))


@router.delete("/campaigns/{campaign_id}", status_code=204)
def delete_campaign(campaign_id: int, db: Session = Depends(get_db)) -> Response:
    campaigns.delete_campaign(db, campaign_id)
    return Response(status_code=204)


@router.post("/campaigns/{campaign_id}/run", response_model=RunOut, status_code=201)
def run_campaign(campaign_id: int, request: Request, db: Session = Depends(get_db)) -> RunOut:
    run = campaigns.run_now(db, campaign_id)
    _wake(request)
    return run_out(db, run)


@router.post("/campaigns/{campaign_id}/cancel", response_model=RunOut)
def cancel_campaign(campaign_id: int, db: Session = Depends(get_db)) -> RunOut:
    return run_out(db, campaigns.cancel_run(db, campaign_id))


@router.get("/coverage", response_model=CoverageMatrix)
def coverage_matrix(
    region_id: Optional[int] = Query(default=None, ge=1),
    category_id: list[int] = Query(default=[]),
    place_id: list[int] = Query(default=[]),
    only_searched: bool = False,
    db: Session = Depends(get_db),
) -> CoverageMatrix:
    return CoverageMatrix(**coverage.matrix(db, region_id=region_id, category_ids=category_id,
                                            place_ids=place_id, only_searched=only_searched))
