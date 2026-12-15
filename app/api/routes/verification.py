"""Website verification & contacts API (stage 6).

Job state, events, pause / resume / cancel are not repeated here: the existing
/api/discovery/jobs/{id}, /events, /pause, /resume and /cancel routes work for
every job type (they only use app.workers.queue).
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.database.session import get_db
from app.models.job import JobStatus, JobType
from app.models.verification import EvidenceClassification, WebsiteStatus
from app.schemas.verification import (
    LIST_FILTERS,
    UNCHECKED,
    BusinessIdsResponse,
    ContactCollectionOut,
    ManualWebsiteDecision,
    NextUndeterminedOut,
    VerificationBusinessDetail,
    VerificationBusinessList,
    VerificationJobCreate,
    VerificationJobListResponse,
    VerificationJobOut,
    WebsiteCheckDetail,
    WebsiteCheckListResponse,
)
from app.services.contacts import factory as contacts_factory
from app.services.contacts.service import ContactCollectionError, collect_contacts
from app.services.verification import service, views
from app.services.verification.factory import build_classifier
from app.services.verification.jobs import create_verification_job
from app.services.verification.safety import UnsafeUrlError, parse_safe_url
from app.workers import queue

router = APIRouter(prefix="/verification", tags=["verification"])

_STATUS_PATTERN = "^(" + "|".join(LIST_FILTERS) + ")$"


@router.get("/businesses", response_model=VerificationBusinessList)
def list_businesses(
    status: Optional[str] = Query(default=None, pattern=_STATUS_PATTERN),
    q: Optional[str] = Query(default=None, max_length=100),
    job_id: Optional[int] = Query(default=None, ge=1),
    city: Optional[str] = Query(default=None, max_length=255),
    category_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> VerificationBusinessList:
    return views.list_businesses(db, status=status, q=q, job_id=job_id, limit=limit,
                                 offset=offset, city=city or None, category_id=category_id)


@router.get("/businesses/ids", response_model=BusinessIdsResponse)
def business_ids(
    status: Optional[str] = Query(default=None, pattern=_STATUS_PATTERN),
    q: Optional[str] = Query(default=None, max_length=100),
    job_id: Optional[int] = Query(default=None, ge=1),
    city: Optional[str] = Query(default=None, max_length=255),
    category_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> BusinessIdsResponse:
    return views.business_ids(db, status=status, q=q, job_id=job_id, city=city or None,
                              category_id=category_id)


@router.get("/businesses/next", response_model=NextUndeterminedOut)
def next_undetermined(
    after_id: Optional[int] = Query(default=None, ge=1),
    status: Optional[str] = Query(default=None, pattern=_STATUS_PATTERN),
    q: Optional[str] = Query(default=None, max_length=100),
    job_id: Optional[int] = Query(default=None, ge=1),
    city: Optional[str] = Query(default=None, max_length=255),
    category_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> NextUndeterminedOut:
    """Stage 12.4 (Quick Review): the next business without a decision (read only)."""
    return views.next_undetermined(db, after_id=after_id, status=status, q=q, job_id=job_id,
                                   city=city or None, category_id=category_id)


@router.get("/businesses/{business_id}", response_model=VerificationBusinessDetail)
def read_business(business_id: int, db: Session = Depends(get_db)) -> VerificationBusinessDetail:
    return views.business_detail(db, business_id)


@router.get("/businesses/{business_id}/checks", response_model=WebsiteCheckListResponse)
def business_checks(
    business_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> WebsiteCheckListResponse:
    return views.business_checks(db, business_id, limit=limit, offset=offset)


@router.post("/businesses/{business_id}/manual", response_model=VerificationBusinessDetail)
def manual_decision(
    business_id: int, data: ManualWebsiteDecision, db: Session = Depends(get_db)
) -> VerificationBusinessDetail:
    business = views.get_live_business(db, business_id)
    if data.expected_status is not None:
        current = business.website_status or UNCHECKED
        if current != data.expected_status and service.is_manual_status(db, business):
            label = WebsiteStatus.LABELS.get(current, current)
            raise ConflictError(f"Рішення щодо сайту вже змінено вручну: «{label}». "
                                "Перевір картку ще раз", code="stale_status")
    if data.url:
        settings = get_settings()
        try:  # the same SSRF rules as every fetch: no local hosts, private IPs or odd ports
            parse_safe_url(data.url, settings.verification_ports)
        except UnsafeUrlError as exc:
            raise ValidationAppError(f"Цю адресу не можна використати: {exc}") from exc
        if build_classifier(settings).classify(data.url) != EvidenceClassification.OWN_SITE:
            raise ValidationAppError(
                "Це профіль у соцмережі, каталог або карта, а не власний сайт бізнесу. "
                "Такі посилання зберігаються як контакти"
            )
    service.set_manual_decision(db, business.id, status=data.status, url=data.url,
                                note=data.note)
    return views.business_detail(db, business.id)


@router.post("/businesses/{business_id}/contacts/collect", response_model=ContactCollectionOut)
def collect_business_contacts(
    business_id: int, db: Session = Depends(get_db)
) -> ContactCollectionOut:
    """Collect contacts now: stored sources, plus the website if its status is WEBSITE_FOUND.

    Synchronous and bounded: at most CONTACTS_MAX_PAGES pages of one site (plus
    robots.txt), each with the VERIFICATION_* timeouts and size limits.
    """
    business = views.get_live_business(db, business_id)
    collector = contacts_factory.build_collector(get_settings())
    try:
        result = collect_contacts(db, business.id, collector)
    except ContactCollectionError as exc:  # deleted or merged while the site was read
        raise NotFoundError(str(exc)) from exc
    finally:
        collector.close()
    return views.collection_out(db, result)


@router.get("/checks/{check_id}", response_model=WebsiteCheckDetail)
def read_check(check_id: int, db: Session = Depends(get_db)) -> WebsiteCheckDetail:
    return views.check_detail(db, check_id)


@router.post("/jobs", response_model=VerificationJobOut, status_code=201)
def create_job(data: VerificationJobCreate, db: Session = Depends(get_db)) -> VerificationJobOut:
    job = create_verification_job(
        db, business_ids=data.business_ids, recheck=data.recheck,
        collect_contacts=data.collect_contacts,
    )
    return views.verification_job_out(job)


@router.get("/jobs", response_model=VerificationJobListResponse)
def list_jobs(
    status: Optional[list[str]] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> VerificationJobListResponse:
    statuses = [s for s in (status or []) if s in JobStatus.ALL] or None
    items, total = queue.list_jobs(
        db, job_type=JobType.VERIFICATION, statuses=statuses, limit=limit, offset=offset
    )
    return VerificationJobListResponse(
        items=[views.verification_job_out(job) for job in items], total=total
    )
