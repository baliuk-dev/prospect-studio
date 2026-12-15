"""API of stage 11.6: publishing demos on the public demo server, client feedback.

The public server itself is a separate process (app/public_server); these endpoints only
write its folder, read its feedback file and report whether it answers on its port.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.publishing import FeedbackStatus
from app.schemas.publishing import (
    FeedbackAccept,
    FeedbackList,
    FeedbackOut,
    FeedbackStatusValue,
    ImportOut,
    PublicationList,
    PublicationOut,
    PublicationPatch,
    PublishIn,
    PublishingSettings,
    ServerStatus,
)
from app.services.demo_studio.service import get_demo
from app.services.publishing import feedback, service
from app.services.publishing.common import (
    ensure_ready,
    get_publishing_settings,
    save_publishing_settings,
)
from app.services.publishing.status import forget, server_status

router = APIRouter(tags=["publishing"])


# ---------- publication of one demo ----------

@router.get("/demo-studio/demos/{demo_id}/publication", response_model=PublicationOut)
def get_publication(demo_id: int, db: Session = Depends(get_db)) -> PublicationOut:
    demo = get_demo(db, demo_id)
    ensure_ready(db)
    feedback.import_if_stale(db, get_settings())
    return service.publication_out(db, get_settings(), demo)


@router.post("/demo-studio/demos/{demo_id}/publication", response_model=PublicationOut)
def publish_demo(demo_id: int, data: Optional[PublishIn] = None,
                 db: Session = Depends(get_db)) -> PublicationOut:
    demo = get_demo(db, demo_id)
    return service.publish(db, get_settings(), demo,
                           feedback_enabled=(data or PublishIn()).feedback_enabled)


@router.patch("/demo-studio/demos/{demo_id}/publication", response_model=PublicationOut)
def update_publication(demo_id: int, data: PublicationPatch,
                       db: Session = Depends(get_db)) -> PublicationOut:
    demo = get_demo(db, demo_id)
    return service.set_feedback(db, get_settings(), demo, data.feedback_enabled)


@router.delete("/demo-studio/demos/{demo_id}/publication", response_model=PublicationOut)
def unpublish_demo(demo_id: int, db: Session = Depends(get_db)) -> PublicationOut:
    demo = get_demo(db, demo_id)
    return service.unpublish(db, get_settings(), demo)


# ---------- the public server ----------

@router.get("/publishing/status", response_model=ServerStatus)
def publishing_status(refresh: bool = False, db: Session = Depends(get_db)) -> ServerStatus:
    if refresh:
        forget()
    return server_status(db, get_settings())


@router.get("/publishing/settings", response_model=PublishingSettings)
def get_settings_route(db: Session = Depends(get_db)) -> PublishingSettings:
    return get_publishing_settings(db)


@router.put("/publishing/settings", response_model=PublishingSettings)
def put_settings_route(data: PublishingSettings,
                       db: Session = Depends(get_db)) -> PublishingSettings:
    return save_publishing_settings(db, data)


@router.get("/publishing/publications", response_model=PublicationList)
def publications(db: Session = Depends(get_db)) -> PublicationList:
    ensure_ready(db)
    feedback.import_if_stale(db, get_settings())
    return service.list_publications(db, get_settings())


@router.post("/publishing/import", response_model=ImportOut)
def import_now(db: Session = Depends(get_db)) -> ImportOut:
    ensure_ready(db)
    return feedback.import_feedback(db, get_settings())


# ---------- feedback ----------

@router.get("/feedback", response_model=FeedbackList)
def list_feedback(status: FeedbackStatusValue = FeedbackStatus.NEW,
                  business_id: Optional[int] = Query(default=None, ge=1),
                  limit: int = Query(default=50, ge=1, le=200),
                  offset: int = Query(default=0, ge=0, le=100000),
                  db: Session = Depends(get_db)) -> FeedbackList:
    return feedback.list_feedback(db, get_settings(), status=status, business_id=business_id,
                                  limit=limit, offset=offset)


@router.post("/feedback/{feedback_id}/accept", response_model=FeedbackOut)
def accept_feedback(feedback_id: int, data: Optional[FeedbackAccept] = None,
                    db: Session = Depends(get_db)) -> FeedbackOut:
    return feedback.accept(db, get_settings(), feedback_id, data or FeedbackAccept())


@router.post("/feedback/{feedback_id}/spam", response_model=FeedbackOut)
def spam_feedback(feedback_id: int, db: Session = Depends(get_db)) -> FeedbackOut:
    return feedback.set_status(db, feedback_id, FeedbackStatus.SPAM)


@router.post("/feedback/{feedback_id}/restore", response_model=FeedbackOut)
def restore_feedback(feedback_id: int, db: Session = Depends(get_db)) -> FeedbackOut:
    return feedback.set_status(db, feedback_id, FeedbackStatus.NEW)
