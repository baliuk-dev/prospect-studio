"""API of stage 11.4: sequences of touches, enrollments, notifications and "My day".

Nothing here sends a message: a due step is a task in "My day" and a notification.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.sequences import (
    EnrollIn,
    EnrollmentList,
    EnrollmentOut,
    EnrollResult,
    LeadSequenceState,
    MarkRead,
    NotificationFeed,
    PostponeIn,
    SequenceIn,
    SequenceOut,
    SequenceUpdate,
    StepAction,
    TodayOut,
)
from app.services.crm.timeutil import MAX_OFFSET
from app.services.notify import scanner
from app.services.notify import service as notify_service
from app.services.sequences import engine, service
from app.services.sequences.common import ensure_ready
from app.services.today import MAX_LIMIT, my_day

router = APIRouter(tags=["sequences"])
TzOffset = Optional[int]


def _tz(tz_offset: TzOffset = Query(default=None, ge=-MAX_OFFSET, le=MAX_OFFSET)) -> TzOffset:
    return tz_offset


# ---------- sequences ----------

@router.get("/sequences", response_model=list[SequenceOut])
def list_sequences(tz_offset: TzOffset = Depends(_tz), db: Session = Depends(get_db)):
    return service.list_sequences(db, tz_offset=tz_offset)


@router.post("/sequences", response_model=SequenceOut, status_code=201)
def create_sequence(data: SequenceIn, db: Session = Depends(get_db)):
    return service.create_sequence(db, data)


@router.get("/sequences/{sequence_id}", response_model=SequenceOut)
def get_sequence(sequence_id: int, db: Session = Depends(get_db)):
    return service.get_sequence(db, sequence_id)


@router.patch("/sequences/{sequence_id}", response_model=SequenceOut)
def update_sequence(sequence_id: int, data: SequenceUpdate, db: Session = Depends(get_db)):
    return service.update_sequence(db, sequence_id, data)


@router.delete("/sequences/{sequence_id}", status_code=204)
def delete_sequence(sequence_id: int, db: Session = Depends(get_db)) -> Response:
    service.delete_sequence(db, sequence_id)
    return Response(status_code=204)


@router.get("/sequences/{sequence_id}/enrollments", response_model=EnrollmentList)
def list_enrollments(
    sequence_id: int,
    status: Optional[Literal["OPEN", "ACTIVE", "PAUSED", "COMPLETED", "STOPPED"]] = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tz_offset: TzOffset = Depends(_tz),
    db: Session = Depends(get_db),
):
    return service.list_enrollments(db, sequence_id, status=status, limit=limit,
                                    offset=offset, tz_offset=tz_offset)


@router.post("/sequences/{sequence_id}/enroll", response_model=EnrollResult)
def enroll(sequence_id: int, data: EnrollIn, db: Session = Depends(get_db)):
    return engine.enroll(db, sequence_id, data.business_ids)


# ---------- one enrollment ----------

@router.post("/sequences/enrollments/{enrollment_id}/postpone", response_model=EnrollmentOut,
             name="postpone_enrollment")
def postpone(enrollment_id: int, data: PostponeIn, tz_offset: TzOffset = Depends(_tz),
             db: Session = Depends(get_db)):
    return engine.act(db, enrollment_id, "postpone", days=data.days, tz_offset=tz_offset)


@router.post("/sequences/enrollments/{enrollment_id}/{action}", response_model=EnrollmentOut)
def enrollment_action(enrollment_id: int,
                      action: Literal["complete", "skip", "pause", "resume", "stop"],
                      data: Optional[StepAction] = None, tz_offset: TzOffset = Depends(_tz),
                      db: Session = Depends(get_db)):
    expected = data.expected_step if data else None
    return engine.act(db, enrollment_id, action, expected_step=expected, tz_offset=tz_offset)


@router.get("/crm/leads/{business_id}/sequence", response_model=LeadSequenceState)
def lead_sequence(business_id: int, tz_offset: TzOffset = Depends(_tz),
                  db: Session = Depends(get_db)):
    return engine.lead_state(db, business_id, tz_offset=tz_offset)


# ---------- notifications ----------

@router.get("/notifications", response_model=NotificationFeed)
def notifications(limit: int = Query(default=20, ge=1, le=100), unread: bool = False,
                  db: Session = Depends(get_db)):
    ensure_ready(db)
    scanner.scan_if_stale(db, key=get_settings().effective_database_url)
    return notify_service.feed(db, limit=limit, unread_only=unread)


@router.post("/notifications/read")
def mark_read(data: MarkRead, db: Session = Depends(get_db)) -> dict:
    return {"updated": notify_service.mark_read(db, data)}


# ---------- my day ----------

@router.get("/today", response_model=TodayOut)
def today(tz_offset: TzOffset = Depends(_tz),
          overdue_limit: Optional[int] = Query(default=None, ge=1, le=MAX_LIMIT),
          today_limit: Optional[int] = Query(default=None, ge=1, le=MAX_LIMIT),
          db: Session = Depends(get_db)):
    """Stage 12.1: overdue_limit / today_limit = "show more" of each list (100 by default)."""
    return my_day(db, tz_offset=tz_offset, overdue_limit=overdue_limit,
                  today_limit=today_limit)
