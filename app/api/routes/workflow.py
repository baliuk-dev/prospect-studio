"""Stage 12.4 (2.2.0): sales workflow of a lead — the progress stepper and the leads that
share a phone (merge / «different» only on the person's request)."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.routes.demo_studio import request_origin
from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.workflow import (
    PhoneDifferentOut,
    PhoneMatchesOut,
    PhoneMergeIn,
    PhoneMergeOut,
    SalesProgressOut,
)
from app.services.workflow import phones, progress

router = APIRouter(prefix="/crm/leads", tags=["workflow"])


@router.get("/{business_id}/progress", response_model=SalesProgressOut)
def lead_progress(business_id: int, request: Request,
                  db: Session = Depends(get_db)) -> SalesProgressOut:
    """Seven steps from the stored facts only (read only, no status is changed)."""
    return progress.progress(db, business_id, get_settings(), request_origin(request))


@router.get("/{business_id}/phone-matches", response_model=PhoneMatchesOut)
def phone_matches(business_id: int, db: Session = Depends(get_db)) -> PhoneMatchesOut:
    return phones.phone_matches(db, business_id)


@router.post("/{business_id}/phone-matches/{other_id}/merge", response_model=PhoneMergeOut)
def merge_phone_match(business_id: int, other_id: int, data: PhoneMergeIn,
                      db: Session = Depends(get_db)) -> PhoneMergeOut:
    return phones.merge(db, business_id, other_id, data.keep_id)


@router.post("/{business_id}/phone-matches/{other_id}/different",
             response_model=PhoneDifferentOut)
def different_phone_match(business_id: int, other_id: int,
                          db: Session = Depends(get_db)) -> PhoneDifferentOut:
    return phones.mark_different(db, business_id, other_id)
