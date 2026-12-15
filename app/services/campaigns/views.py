"""Campaign -> API schema (names of places / categories, the current run with its jobs)."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category, GeoPlace, Job
from app.models.automation import Campaign, CampaignRun, RunStage, RunStatus
from app.schemas.automation import CampaignDetail, CampaignOut, NamedRef, RunOut
from app.services.campaigns.service import runs_of
from app.services.discovery.views import job_out
from app.workers.timeutil import as_utc


def _names(db: Session, model, ids: list[int], attr: str) -> list[NamedRef]:
    if not ids:
        return []
    rows = {row.id: getattr(row, attr) for row in db.scalars(select(model)
                                                             .where(model.id.in_(ids)))}
    return [NamedRef(id=i, name=rows.get(i, f"#{i} (видалено)")) for i in ids]


def run_out(db: Session, run: CampaignRun, *, with_jobs: bool = True) -> RunOut:
    def job(job_id):
        item = db.get(Job, job_id) if (with_jobs and job_id) else None
        return job_out(item) if item is not None else None

    return RunOut(
        id=run.id, status=run.status, status_label=RunStatus.LABELS.get(run.status, run.status),
        stage=run.stage, stage_label=RunStage.LABELS.get(run.stage, run.stage),
        trigger=run.trigger, started_at=as_utc(run.started_at),
        finished_at=as_utc(run.finished_at), error_message=run.error_message,
        stats=run.stats or {}, discovery_job=job(run.discovery_job_id),
        verification_job=job(run.verification_job_id),
    )


def _last_run(db: Session, campaign_id: int):
    return db.scalar(select(CampaignRun).where(CampaignRun.campaign_id == campaign_id)
                     .order_by(CampaignRun.id.desc()).limit(1))


def campaign_out(db: Session, campaign: Campaign) -> CampaignOut:
    last = _last_run(db, campaign.id)
    places = list(campaign.place_ids or [])
    categories = list(campaign.category_ids or [])
    return CampaignOut(
        id=campaign.id, name=campaign.name,
        places=_names(db, GeoPlace, places, "name"),
        categories=_names(db, Category, categories, "name_uk"),
        units=len(places) * len(categories), verify=bool(campaign.verify),
        recheck=bool(campaign.recheck), schedule_days=campaign.schedule_days,
        is_active=bool(campaign.is_active), next_run_at=as_utc(campaign.next_run_at),
        last_run_at=as_utc(campaign.last_run_at), note=campaign.note,
        created_at=as_utc(campaign.created_at),
        running=bool(last is not None and last.status == RunStatus.RUNNING),
        last_run=run_out(db, last) if last is not None else None,
    )


def campaign_detail(db: Session, campaign: Campaign) -> CampaignDetail:
    base = campaign_out(db, campaign)
    return CampaignDetail(**base.model_dump(),
                          runs=[run_out(db, run, with_jobs=False)
                                for run in runs_of(db, campaign.id)])
