"""The campaign pipeline (stage 11.2): search -> website verification -> score.

advance() is called by the CampaignRunner thread every few seconds (and by tests). Each
call starts due scheduled runs and moves every running run one step further when the job
of its current stage has finished. Every transition is a conditional UPDATE, and the
stage is stored before the next job is created, so a crash or a restart at any moment
continues from the same place: the jobs themselves resume from their cursor.
"""
import logging
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import Business, BusinessSource, Job
from app.models.automation import Campaign, CampaignRun, RunStage, RunStatus, RunTrigger
from app.models.business import Contact, ContactType
from app.models.job import JobStatus, JobType
from app.models.mixins import utcnow
from app.models.scoring import LeadScore
from app.models.verification import WebsiteStatus
from app.services.campaigns.service import active_run, start_run
from app.services.deduplication.service import resolve_live
from app.services.verification.jobs import businesses_word
from app.workers.queue import create_job
from app.workers.timeutil import as_utc

logger = logging.getLogger(__name__)

NO_SITE = (WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, WebsiteStatus.WEBSITE_NOT_FOUND)
_CHUNK = 500


def found_business_ids(db: Session, job_id: int) -> list[int]:
    """Live businesses returned by a search job (merged ones -> the record kept)."""
    return live_ids(db, list(db.scalars(select(BusinessSource.business_id)
                                        .where(BusinessSource.job_id == job_id).distinct())))


def live_ids(db: Session, ids: list[int]) -> list[int]:
    live: list[int] = []
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start:start + _CHUNK]
        for business in db.scalars(select(Business).where(Business.id.in_(chunk))):
            kept = resolve_live(db, business)
            if not kept.is_deleted and kept.merged_into_id is None:
                live.append(kept.id)
    return sorted(set(live))


def _move(db: Session, run: CampaignRun, expected: str, **values) -> bool:
    """Conditional transition: only a run that is still RUNNING in stage `expected`."""
    result = db.execute(update(CampaignRun).where(
        CampaignRun.id == run.id, CampaignRun.status == RunStatus.RUNNING,
        CampaignRun.stage == expected).values(updated_at=utcnow(), **values))
    db.commit()
    db.refresh(run)
    return result.rowcount == 1


def _finish(db: Session, run: CampaignRun, expected: str, status: str,
            error: Optional[str] = None, **values) -> bool:
    return _move(db, run, expected, status=status, finished_at=utcnow(), error_message=error,
                 **values)


def _stats(run: CampaignRun, **extra) -> dict:
    return {**(run.stats or {}), **extra}


def _score(db: Session, run: CampaignRun) -> dict:
    ids = list(run.business_ids or [])
    stats: dict = {}
    from app.services.scoring import service as scoring

    if ids and scoring.ready(db):
        scoring.store(db, ids)
        tiers = dict(db.execute(select(LeadScore.tier, func.count())
                                .where(LeadScore.business_id.in_(ids[:30000]))
                                .group_by(LeadScore.tier)).all())
        stats["scored"] = sum(tiers.values())
        stats["hot"] = int(tiers.get("HOT", 0))
        stats["warm"] = int(tiers.get("WARM", 0))
    if ids:
        no_site = 0
        for start in range(0, len(ids), _CHUNK):
            no_site += db.scalar(select(func.count(Business.id)).where(
                Business.id.in_(ids[start:start + _CHUNK]),
                Business.website_status.in_(NO_SITE))) or 0
        stats["no_site"] = no_site
    return stats


def _verification_job(db: Session, run: CampaignRun) -> Optional[Job]:
    """The VERIFICATION job of this run: an existing one (a crash right after it was
    queued) or a new one. The run id in the payload makes this idempotent."""
    existing = db.scalar(select(Job).where(
        Job.type == JobType.VERIFICATION,
        Job.payload["campaign_run_id"].as_integer() == run.id).order_by(Job.id).limit(1))
    if existing is not None:
        return existing
    ids = live_ids(db, list(run.business_ids or []))
    if not ids:
        return None
    campaign = db.get(Campaign, run.campaign_id)
    recheck = bool(campaign and campaign.recheck)
    name = campaign.name if campaign else f"#{run.campaign_id}"
    return create_job(db, job_type=JobType.VERIFICATION,
                      title=f"Кампанія «{name}» · Перевірка сайтів: {businesses_word(len(ids))}",
                      payload={"business_ids": ids, "recheck": recheck, "collect_contacts": True,
                               "campaign_run_id": run.id},
                      progress_total=len(ids))


def _advance_run(db: Session, run: CampaignRun) -> bool:
    if run.stage == RunStage.DISCOVERY:
        job = db.get(Job, run.discovery_job_id) if run.discovery_job_id else None
        if job is None:
            return _finish(db, run, RunStage.DISCOVERY, RunStatus.FAILED,
                           "Завдання пошуку видалено")
        if job.status == JobStatus.FAILED:
            return _finish(db, run, RunStage.DISCOVERY, RunStatus.FAILED,
                           f"Пошук: {job.error_message or 'помилка'}")
        if job.status == JobStatus.CANCELLED:
            return _finish(db, run, RunStage.DISCOVERY, RunStatus.CANCELLED,
                           "Пошук скасовано. Знайдене залишилось у базі")
        if job.status != JobStatus.COMPLETED:
            return False
        ids = found_business_ids(db, job.id)
        stats = _stats(run, received=job.processed_count, new=job.found_count,
                       businesses=len(ids), failed_requests=job.error_count)
        campaign = db.get(Campaign, run.campaign_id)
        next_stage = RunStage.VERIFICATION if (campaign and campaign.verify and ids) \
            else RunStage.SCORING
        return _move(db, run, RunStage.DISCOVERY, stage=next_stage, business_ids=ids,
                     stats=stats)

    if run.stage == RunStage.VERIFICATION:
        if run.verification_job_id is None:
            job = _verification_job(db, run)
            if job is None:
                return _move(db, run, RunStage.VERIFICATION, stage=RunStage.SCORING,
                             stats=_stats(run, verification_error="усі знайдені бізнеси "
                                          "об'єднано або видалено"))
            return _move(db, run, RunStage.VERIFICATION, verification_job_id=job.id)
        job = db.get(Job, run.verification_job_id)
        if job is None:
            return _move(db, run, RunStage.VERIFICATION, stage=RunStage.SCORING,
                         stats=_stats(run, verification_error="Завдання перевірки видалено"))
        if job.status == JobStatus.CANCELLED:
            return _finish(db, run, RunStage.VERIFICATION, RunStatus.CANCELLED,
                           "Перевірку сайтів скасовано. Перевірене залишилось у базі")
        if job.status not in (JobStatus.COMPLETED, JobStatus.FAILED):
            return False
        checked = (job.cursor or {}).get("stats") or {}
        extra = {"verified": int(checked.get("checked", 0)),
                 "sites_found": int(checked.get(WebsiteStatus.WEBSITE_FOUND, 0))}
        if job.status == JobStatus.FAILED:
            extra["verification_error"] = (job.error_message or "помилка")[:300]
        return _move(db, run, RunStage.VERIFICATION, stage=RunStage.SCORING,
                     stats=_stats(run, **extra))

    if run.stage == RunStage.SCORING:
        stats = _stats(run, **_score(db, run))
        warning = stats.get("verification_error")
        done = _finish(db, run, RunStage.SCORING, RunStatus.COMPLETED,
                       f"Перевірка сайтів: {warning}" if warning else None,
                       stage=RunStage.DONE, stats=stats)
        if done:
            _notify_done(db, run, stats)
        return done
    return False


def top_leads(db: Session, ids: list[int], limit: int = 5) -> list[str]:
    """One text line per best-scored business of the run (the Telegram report)."""
    rows = db.execute(select(Business.id, Business.name, Business.city_name, LeadScore.score)
                      .join(LeadScore, LeadScore.business_id == Business.id)
                      .where(Business.id.in_(ids[:30000]), Business.website_status.in_(NO_SITE))
                      .order_by(LeadScore.score.desc(), Business.id).limit(limit)).all()
    lines = []
    for business_id, name, city, score in rows:
        phone = db.scalar(select(Contact.value_raw).where(
            Contact.business_id == business_id, Contact.type == ContactType.PHONE,
            Contact.deleted_at.is_(None)).order_by(Contact.is_primary.desc(), Contact.id).limit(1))
        lines.append(" · ".join(str(x) for x in (f"{score}  {name}", city, phone) if x))
    return lines


def _notify_done(db: Session, run: CampaignRun, stats: dict) -> None:
    """Stage 11.4: a notification in the bell (no-op on a database older than 0011)."""
    from app.models.sequences import NotificationKind
    from app.services.notify.service import notify

    try:
        campaign = db.get(Campaign, run.campaign_id)
        name = campaign.name if campaign else f"#{run.campaign_id}"
        parts = [f"нових бізнесів: {int(stats.get('new', 0))}"]
        if stats.get("hot"):
            parts.append(f"гарячих: {int(stats['hot'])}")
        if stats.get("no_site"):
            parts.append(f"без сайту: {int(stats['no_site'])}")
        body = ", ".join(parts).capitalize()
        leads = top_leads(db, list(run.business_ids or []))
        if leads:
            body += "\n\nТоп без сайту:\n" + "\n".join(leads)
        if notify(db, kind=NotificationKind.CAMPAIGN, title=f"Кампанія «{name}» завершена",
                  body=body, url="/lead-finder/campaigns",
                  dedupe_key=f"campaign-run:{run.id}") is not None:
            db.commit()
    except Exception:  # noqa: BLE001 - a notification never breaks the pipeline
        db.rollback()
        logger.exception("Campaign notification failed (run %s)", run.id)


def start_due(db: Session, now=None) -> int:
    now = as_utc(now or utcnow())
    started = 0
    due = list(db.scalars(select(Campaign).where(
        Campaign.is_active.is_(True), Campaign.schedule_days.is_not(None),
        Campaign.next_run_at.is_not(None), Campaign.next_run_at <= now)))
    for campaign in due:
        if active_run(db, campaign.id) is not None:
            continue  # still busy with the previous run: try again next time
        try:
            start_run(db, campaign, RunTrigger.SCHEDULE)
            started += 1
        except Exception:  # noqa: BLE001 - one campaign must not stop the others
            db.rollback()
            logger.exception("Scheduled run of campaign %s failed to start", campaign.id)
    return started


def advance(db: Session, now=None) -> int:
    """Start due runs, then move every running run as far as its jobs allow.
    Returns the number of transitions made."""
    db.expire_all()  # job states are written by the worker in other sessions
    changes = start_due(db, now)
    for run in list(db.scalars(select(CampaignRun).where(
            CampaignRun.status == RunStatus.RUNNING).order_by(CampaignRun.id))):
        for _ in range(4):  # DISCOVERY -> VERIFICATION (job) -> SCORING -> DONE
            try:
                moved = _advance_run(db, run)
            except Exception:  # noqa: BLE001 - keep the other runs going
                db.rollback()
                logger.exception("Campaign run %s could not advance", run.id)
                break
            if not moved:
                break
            changes += 1
            if run.status != RunStatus.RUNNING:
                break
    return changes
