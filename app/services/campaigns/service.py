"""Campaigns (stage 11.2): saved searches with a schedule; starting and stopping runs.

A run is the pipeline "search -> website verification -> score" of one campaign; the
stages themselves are jobs of the existing queue (see pipeline.py).
"""
from datetime import timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.database.readiness import STAGE_11_2
from app.models import Category, GeoPlace, Job
from app.models.automation import Campaign, CampaignRun, RunStage, RunStatus, RunTrigger
from app.models.job import JobStatus
from app.models.mixins import utcnow
from app.services.discovery.jobs import create_discovery_job
from app.services.schema_guard import ensure
from app.workers import queue
from app.workers.timeutil import as_utc

MAX_CAMPAIGNS = 200
WHAT = "кампанії пошуку, покриття ринку, імпорт"


def ensure_ready(db: Session) -> None:
    ensure(db, STAGE_11_2, "1.2.0", WHAT)


def get_campaign(db: Session, campaign_id: int) -> Campaign:
    ensure_ready(db)
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise NotFoundError("Кампанію не знайдено")
    return campaign


def active_run(db: Session, campaign_id: int) -> Optional[CampaignRun]:
    return db.scalar(select(CampaignRun).where(CampaignRun.campaign_id == campaign_id,
                                               CampaignRun.status == RunStatus.RUNNING)
                     .order_by(CampaignRun.id.desc()).limit(1))


def _check_targets(db: Session, place_ids: list[int], category_ids: list[int]) -> None:
    places = {p.id for p in db.scalars(select(GeoPlace).where(GeoPlace.id.in_(place_ids),
                                                              GeoPlace.is_active.is_(True)))}
    missing = [pid for pid in place_ids if pid not in places]
    if missing:
        raise ValidationAppError("Деякі населені пункти не знайдено",
                                 details={"place_ids": missing})
    categories = {c.id for c in db.scalars(select(Category).where(
        Category.id.in_(category_ids), Category.is_active.is_(True)))}
    missing = [cid for cid in category_ids if cid not in categories]
    if missing:
        raise ValidationAppError("Деякі категорії не знайдено або вимкнено",
                                 details={"category_ids": missing})
    units = len(place_ids) * len(category_ids)
    limit = get_settings().discovery_max_units
    if units > limit:
        raise ValidationAppError(f"Забагато запитів ({units}). Максимум {limit}: зменш "
                                 "кількість місць або категорій")


def _next_run(campaign: Campaign, base=None):
    if not campaign.schedule_days or not campaign.is_active:
        return None
    return as_utc(base or utcnow()) + timedelta(days=campaign.schedule_days)


def create_campaign(db: Session, data) -> Campaign:
    ensure_ready(db)
    if db.scalar(select(func.count(Campaign.id))) >= MAX_CAMPAIGNS:
        raise ConflictError(f"Можна мати до {MAX_CAMPAIGNS} кампаній", code="too_many")
    _check_targets(db, data.place_ids, data.category_ids)
    campaign = Campaign(name=data.name, place_ids=list(data.place_ids),
                        category_ids=list(data.category_ids), verify=data.verify,
                        recheck=data.recheck, schedule_days=data.schedule_days,
                        is_active=data.is_active, note=data.note)
    db.add(campaign)
    db.flush()
    if data.run_now:
        start_run(db, campaign, RunTrigger.MANUAL, commit=False)
    else:
        campaign.next_run_at = _next_run(campaign)
    db.commit()
    return campaign


def update_campaign(db: Session, campaign_id: int, data) -> Campaign:
    campaign = get_campaign(db, campaign_id)
    values = data.model_dump(exclude_unset=True)
    if "place_ids" in values or "category_ids" in values:
        _check_targets(db, values.get("place_ids", campaign.place_ids),
                       values.get("category_ids", campaign.category_ids))
    schedule_changed = any(k in values for k in ("schedule_days", "is_active"))
    for key, value in values.items():
        setattr(campaign, key, list(value) if isinstance(value, list) else value)
    if schedule_changed:
        campaign.next_run_at = _next_run(campaign, campaign.last_run_at)
        if campaign.next_run_at is not None and campaign.next_run_at < utcnow():
            campaign.next_run_at = utcnow()
    db.commit()
    return campaign


def delete_campaign(db: Session, campaign_id: int) -> None:
    campaign = get_campaign(db, campaign_id)
    if active_run(db, campaign.id) is not None:
        raise ConflictError("Кампанія зараз виконується. Спершу зупини запуск",
                            code="campaign_running")
    db.delete(campaign)
    db.commit()


def start_run(db: Session, campaign: Campaign, trigger: str = RunTrigger.MANUAL, *,
              commit: bool = True) -> CampaignRun:
    """A new run: the search job is queued now, the next stages follow automatically."""
    if active_run(db, campaign.id) is not None:
        raise ConflictError("Кампанія вже виконується", code="campaign_running")
    now = utcnow()
    campaign.last_run_at = now
    campaign.next_run_at = _next_run(campaign, now)
    try:
        job = create_discovery_job(db, place_ids=list(campaign.place_ids or []),
                                   category_ids=list(campaign.category_ids or []),
                                   all_ukraine=False, settings=get_settings())
    except ValidationAppError as exc:
        if trigger == RunTrigger.MANUAL:
            raise
        run = CampaignRun(campaign_id=campaign.id, status=RunStatus.FAILED,
                          stage=RunStage.DISCOVERY, trigger=trigger, error_message=exc.message,
                          finished_at=now)
        db.add(run)
        if commit:
            db.commit()
        return run
    job.title = f"Кампанія «{campaign.name}» · {job.title}"[:255]
    run = CampaignRun(campaign_id=campaign.id, status=RunStatus.RUNNING,
                      stage=RunStage.DISCOVERY, trigger=trigger, discovery_job_id=job.id,
                      stats={})
    db.add(run)
    if commit:
        db.commit()
    return run


def run_now(db: Session, campaign_id: int) -> CampaignRun:
    campaign = get_campaign(db, campaign_id)
    return start_run(db, campaign, RunTrigger.MANUAL)


def cancel_run(db: Session, campaign_id: int) -> CampaignRun:
    campaign = get_campaign(db, campaign_id)
    run = active_run(db, campaign.id)
    if run is None:
        raise ConflictError("Кампанія зараз не виконується", code="not_running")
    for job_id in (run.discovery_job_id, run.verification_job_id):
        job = db.get(Job, job_id) if job_id else None
        if job is not None and job.status not in JobStatus.FINAL:
            queue.request_cancel(db, job.id)
    run.status = RunStatus.CANCELLED
    run.finished_at = utcnow()
    run.error_message = "Зупинено вручну. Знайдене й перевірене залишилось у базі"
    db.commit()
    return run


def runs_of(db: Session, campaign_id: int, limit: int = 20) -> list[CampaignRun]:
    return list(db.scalars(select(CampaignRun).where(CampaignRun.campaign_id == campaign_id)
                           .order_by(CampaignRun.id.desc()).limit(limit)))


def list_campaigns(db: Session) -> list[Campaign]:
    ensure_ready(db)
    return list(db.scalars(select(Campaign).order_by(Campaign.name, Campaign.id)))
