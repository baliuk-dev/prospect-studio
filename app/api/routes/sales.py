"""API of stage 11.5: service catalog, sales settings, deals, commercial proposals.

Money is in minor units (kopecks / cents); see app/services/sales/money.py.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.routes.demo_studio import request_origin
from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.sales import (
    BulkDemoIn,
    BulkDemoOut,
    DealIn,
    DealList,
    DealOut,
    DealUpdate,
    LeadSales,
    ProposalConvertIn,
    ProposalCreate,
    ProposalFollowUp,
    ProposalList,
    ProposalOut,
    ProposalStatusIn,
    ProposalUpdate,
    SalesSettings,
    ServiceIn,
    ServiceOut,
    ServiceUpdate,
)
from app.schemas.workflow import SendPreviewOut
from app.services.crm.timeutil import MAX_OFFSET
from app.services.demo_studio.bulk import bulk_create
from app.services.sales import catalog, deals, proposals
from app.services.sales.common import ensure_ready
from app.services.sales.settings import get_sales_settings, save_sales_settings

router = APIRouter(tags=["sales"])

ProposalFilter = Optional[Literal["OPEN", "DRAFT", "SENT", "ACCEPTED", "REJECTED", "EXPIRED",
                                  "CANCELLED"]]
DealFilter = Optional[Literal["OPEN", "CLOSED", "NEW", "PROPOSAL", "NEGOTIATION", "WON",
                              "LOST"]]


def _out(db: Session, request: Request, proposal_id: int) -> ProposalOut:
    return proposals.get_proposal(db, proposal_id, settings=get_settings(),
                                  origin=request_origin(request))


# ---------- settings ----------

@router.get("/sales/settings", response_model=SalesSettings)
def read_settings(db: Session = Depends(get_db)):
    return get_sales_settings(db)


@router.put("/sales/settings", response_model=SalesSettings)
def write_settings(data: SalesSettings, db: Session = Depends(get_db)):
    ensure_ready(db)
    return save_sales_settings(db, data)


# ---------- catalog ----------

@router.get("/services", response_model=list[ServiceOut])
def list_services(active: bool = False, db: Session = Depends(get_db)):
    return catalog.list_services(db, active_only=active)


@router.post("/services", response_model=ServiceOut, status_code=201)
def create_service(data: ServiceIn, db: Session = Depends(get_db)):
    return catalog.create_service(db, data)


@router.get("/services/{service_id}", response_model=ServiceOut)
def get_service(service_id: int, db: Session = Depends(get_db)):
    return catalog.get_service(db, service_id)


@router.patch("/services/{service_id}", response_model=ServiceOut)
def update_service(service_id: int, data: ServiceUpdate, db: Session = Depends(get_db)):
    return catalog.update_service(db, service_id, data)


@router.delete("/services/{service_id}", status_code=204)
def delete_service(service_id: int, db: Session = Depends(get_db)) -> Response:
    catalog.delete_service(db, service_id)
    return Response(status_code=204)


# ---------- deals ----------

@router.get("/deals", response_model=DealList)
def list_deals(
    stage: DealFilter = None,
    business_id: Optional[int] = Query(default=None, ge=1),
    q: Optional[str] = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return deals.list_deals(db, stage=stage, business_id=business_id, q=q, limit=limit,
                            offset=offset)


@router.post("/deals", response_model=DealOut, status_code=201)
def create_deal(data: DealIn, db: Session = Depends(get_db)):
    row = deals.create_deal(db, data)
    return deals.get_deal(db, row.id)


@router.get("/deals/{deal_id}", response_model=DealOut)
def get_deal(deal_id: int, db: Session = Depends(get_db)):
    return deals.get_deal(db, deal_id)


@router.patch("/deals/{deal_id}", response_model=DealOut)
def update_deal(deal_id: int, data: DealUpdate, db: Session = Depends(get_db)):
    return deals.update_deal(db, deal_id, data)


@router.delete("/deals/{deal_id}", status_code=204)
def delete_deal(deal_id: int, db: Session = Depends(get_db)) -> Response:
    deals.delete_deal(db, deal_id)
    return Response(status_code=204)


# ---------- proposals ----------

@router.get("/proposals", response_model=ProposalList)
def list_proposals(
    status: ProposalFilter = None,
    q: Optional[str] = Query(default=None, max_length=200),
    business_id: Optional[int] = Query(default=None, ge=1),
    deal_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return proposals.list_proposals(db, status=status, q=q, business_id=business_id,
                                    deal_id=deal_id, limit=limit, offset=offset)


@router.post("/proposals", response_model=ProposalOut, status_code=201)
def create_proposal(data: ProposalCreate, request: Request, db: Session = Depends(get_db)):
    row = proposals.create_proposal(db, data)
    return _out(db, request, row.id)


@router.get("/proposals/{proposal_id}", response_model=ProposalOut)
def get_proposal(proposal_id: int, request: Request, db: Session = Depends(get_db)):
    return _out(db, request, proposal_id)


@router.patch("/proposals/{proposal_id}", response_model=ProposalOut)
def update_proposal(proposal_id: int, data: ProposalUpdate, request: Request,
                    db: Session = Depends(get_db)):
    proposals.update_proposal(db, proposal_id, data)
    return _out(db, request, proposal_id)


@router.delete("/proposals/{proposal_id}", status_code=204)
def delete_proposal(proposal_id: int, db: Session = Depends(get_db)) -> Response:
    proposals.delete_proposal(db, proposal_id)
    return Response(status_code=204)


@router.post("/proposals/{proposal_id}/status", response_model=ProposalOut)
def change_status(proposal_id: int, data: ProposalStatusIn, request: Request,
                  db: Session = Depends(get_db)):
    _, follow = proposals.change_status_with_follow_up(db, proposal_id, data)
    out = _out(db, request, proposal_id)
    if follow is not None:  # stage 12.4: what «Позначити надісланою» recorded / planned
        out.follow_up = ProposalFollowUp(
            interaction_id=follow.interaction.id if follow.interaction else None,
            reminder=follow.reminder, reminder_existing=follow.reminder_existing)
    return out


@router.get("/proposals/{proposal_id}/send-preview", response_model=SendPreviewOut)
def send_preview(proposal_id: int,
                 tz_offset: Optional[int] = Query(default=None, ge=-MAX_OFFSET, le=MAX_OFFSET),
                 db: Session = Depends(get_db)) -> SendPreviewOut:
    """Stage 12.4: what «Позначити надісланою» will do (an open reminder within 7 days)."""
    return proposals.send_preview(db, proposal_id, tz_offset=tz_offset)


@router.post("/proposals/{proposal_id}/duplicate", response_model=ProposalOut,
             status_code=201)
def duplicate_proposal(proposal_id: int, request: Request, db: Session = Depends(get_db)):
    row = proposals.duplicate_proposal(db, proposal_id)
    return _out(db, request, row.id)


@router.post("/proposals/{proposal_id}/convert", response_model=ProposalOut)
def convert_proposal(proposal_id: int, data: ProposalConvertIn, request: Request,
                     db: Session = Depends(get_db)):
    proposals.convert_proposal(db, proposal_id, data)
    return _out(db, request, proposal_id)


@router.get("/crm/leads/{business_id}/sales", response_model=LeadSales)
def lead_sales(business_id: int, db: Session = Depends(get_db)):
    return proposals.lead_sales(db, business_id)


# ---------- demos for many leads ----------

@router.post("/demo-studio/bulk", response_model=BulkDemoOut)
def bulk_demos(data: BulkDemoIn, db: Session = Depends(get_db)):
    return bulk_create(db, data)
