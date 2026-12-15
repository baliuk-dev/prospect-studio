"""VERIFICATION job handler: website check, then contact collection, one business at a time.

For every business of the job:
 1. the website check (run_check). Businesses that already have a status are
    skipped unless the job is a re-check; MANUAL_CONFIRMED_NO_WEBSITE is kept by
    save_outcome either way. The journal then names the current status first and
    the check result only as "результат перевірки" (it is history);
 2. contact collection (collect_contacts): stored sources (OSM tags) always, the
    website only when the business status is WEBSITE_FOUND. Re-collection is
    idempotent, so a resumed or repeated job never creates duplicates.
The cursor stores the index of the next business and the running totals, so a
paused, failed or interrupted job continues exactly where it stopped (the business
in progress at a crash is processed once more: a second check row, no new contacts).

Network work never runs inside a write transaction (run_check and collect_contacts
commit before going to the network). Fetchers get the plain time.sleep, never
ctx.sleep: a pause / cancel signal raised inside the engine would be swallowed as
a "failed check". Control flags are checked between businesses.
"""
import logging
from dataclasses import dataclass, field
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.models import Business
from app.models.job import EventLevel
from app.models.verification import CheckTrigger, WebsiteCheck, WebsiteStatus
from app.services.contacts.collector import ContactCollector
from app.services.contacts.factory import build_collector
from app.services.contacts.service import (
    ContactCollectionError,
    ContactCollectionResult,
    collect_contacts,
)
from app.services.deduplication.service import resolve_live
from app.services.verification.factory import build_engine
from app.services.verification.pipeline import VerificationEngine
from app.services.verification.service import MANUAL_KEPT_NOTE, run_check
from app.workers.context import JobContext, JobControl, JobFailed

logger = logging.getLogger(__name__)

EngineFactory = Callable[[JobContext], VerificationEngine]
CollectorFactory = Callable[[JobContext], ContactCollector]

STATUS_TEXT = {
    WebsiteStatus.WEBSITE_FOUND: "сайт знайдено",
    WebsiteStatus.WEBSITE_NOT_FOUND: "сайт не знайдено",
    WebsiteStatus.UNCERTAIN: "невизначено",
    WebsiteStatus.WEBSITE_BROKEN: "сайт не працює",
    WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE: "сайту немає (підтверджено вручну)",
}


def default_engine_factory(ctx: JobContext) -> VerificationEngine:
    return build_engine(ctx.settings)


def default_collector_factory(ctx: JobContext) -> ContactCollector:
    return build_collector(ctx.settings)


@dataclass
class BusinessOutcome:
    business_id: int
    label: str
    skipped: Optional[str] = None        # the business was not processed at all
    check: Optional[WebsiteCheck] = None
    check_skipped: bool = False          # status already known and the job is not a re-check
    status: Optional[str] = None         # business status after the check
    contacts: Optional[ContactCollectionResult] = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def check_failed(self) -> bool:
        return self.check is not None and bool(self.check.error_message)

    @property
    def manual_kept(self) -> bool:
        """The check found something else, but the status set by a person stayed."""
        return (self.check is not None and not self.check_failed
                and self.check.status is not None and self.status in WebsiteStatus.MANUAL
                and self.check.status != self.status)


def process_business(
    db: Session, business_id: int, engine: VerificationEngine,
    collector: Optional[ContactCollector], *, recheck: bool, collect: bool = True,
    job_id: Optional[int] = None, seen: Optional[set] = None,
) -> BusinessOutcome:
    """Check one business and collect its contacts. Network problems never raise."""
    business = db.get(Business, business_id)
    if business is None:
        return BusinessOutcome(business_id, f"#{business_id}", skipped="бізнес не знайдено")
    live = resolve_live(db, business)
    outcome = BusinessOutcome(live.id, f"{live.name} (#{live.id})")
    if live.is_deleted or live.merged_into_id is not None:
        outcome.skipped = "бізнес видалено"
        return outcome
    if seen is not None:
        if live.id in seen:
            outcome.skipped = "уже оброблено в цьому завданні (об'єднаний дублікат)"
            return outcome
        seen.add(live.id)

    previous = live.website_status
    db.commit()  # end the read transaction before the network work

    if previous is not None and not recheck:
        outcome.check_skipped = True
        outcome.status = previous
    else:
        trigger = CheckTrigger.RECHECK if previous is not None else CheckTrigger.AUTO
        outcome.check = run_check(db, live.id, engine, trigger=trigger, job_id=job_id)
        if outcome.check.error_message:
            outcome.errors.append(f"перевірка не вдалася: {outcome.check.error_message}")
        db.refresh(live)  # the current status as stored, not the check result
        outcome.status = live.website_status

    if collect:
        try:
            outcome.contacts = collect_contacts(db, live.id, collector)
        except ContactCollectionError as exc:
            db.rollback()
            outcome.errors.append(f"контакти: {exc}")
        else:
            outcome.warnings.extend(f"сайт: {error}" for error in outcome.contacts.errors)
    return outcome


def describe(outcome: BusinessOutcome) -> str:
    if outcome.skipped:
        return f"{outcome.label}: пропущено, {outcome.skipped}"
    parts = []
    status_text = STATUS_TEXT.get(outcome.status or "", "без статусу")
    if outcome.check_skipped:
        parts.append(f"статус уже відомий ({status_text}), перевірку пропущено")
    elif outcome.check is not None and not outcome.check.error_message:
        check = outcome.check
        text = STATUS_TEXT.get(check.status or "", check.status or "без статусу")
        if check.selected_url:
            text += f" {check.selected_url}"
        if check.confidence is not None:
            text += f" (впевненість {round(check.confidence * 100)}%)"
        if outcome.manual_kept or (check.reason and MANUAL_KEPT_NOTE in check.reason):
            # Current status first: the check result is only history here.
            parts.append(f"чинний статус: {status_text}, автоматична перевірка його не змінила")
            parts.append(f"результат перевірки: {text}")
        else:
            parts.append(text)
    contacts = outcome.contacts
    if contacts is not None:
        text = f"контакти: нових {contacts.added}, уже відомих {contacts.known}"
        if contacts.site_url:
            text += f", сторінок сайту {len(contacts.pages)}"
        parts.append(text)
    parts.extend(outcome.errors)
    parts.extend(outcome.warnings)
    return f"{outcome.label}: " + "; ".join(parts)


def _bump(stats: dict, key: str, amount: int = 1) -> None:
    if amount:
        stats[key] = int(stats.get(key, 0)) + amount


def make_verification_handler(
    engine_factory: EngineFactory = default_engine_factory,
    collector_factory: CollectorFactory = default_collector_factory,
):
    def handle(ctx: JobContext) -> None:
        db = ctx.db
        payload = ctx.payload
        ids = [int(value) for value in payload.get("business_ids") or []]
        if not ids:
            raise JobFailed("Немає бізнесів для перевірки")
        recheck = bool(payload.get("recheck", False))
        collect = bool(payload.get("collect_contacts", True))

        cursor = ctx.cursor
        if "next" not in cursor:
            cursor = {"next": 0, "stats": {}}
            ctx.checkpoint(cursor=cursor, progress_total=len(ids), progress_done=0)
        stats = dict(cursor.get("stats") or {})

        engine = engine_factory(ctx)
        collector = collector_factory(ctx) if collect else None
        seen: set = set()
        try:
            for index in range(int(cursor.get("next", 0)), len(ids)):
                found = processed = errors = 0
                try:
                    outcome = process_business(
                        db, ids[index], engine, collector, recheck=recheck, collect=collect,
                        job_id=ctx.job_id, seen=seen,
                    )
                except JobControl:
                    raise
                except Exception as exc:  # noqa: BLE001  one business must not stop the job
                    logger.exception("Verification of business %s failed", ids[index])
                    db.rollback()
                    errors = 1
                    _bump(stats, "errors")
                    ctx.event(f"#{ids[index]}: неочікувана помилка {type(exc).__name__}: "
                              f"{str(exc)[:300]}", level=EventLevel.ERROR)
                else:
                    if outcome.skipped:
                        _bump(stats, "skipped")
                        level = EventLevel.WARNING
                    else:
                        processed = 1
                        if outcome.check is not None:
                            _bump(stats, "checked")
                            if outcome.check_failed:
                                _bump(stats, "check_failed")
                            elif outcome.check.status:
                                _bump(stats, outcome.check.status)
                            if outcome.manual_kept:
                                _bump(stats, "manual_kept")
                        else:
                            _bump(stats, "check_skipped")
                        if outcome.check is not None and outcome.check.status == \
                                WebsiteStatus.WEBSITE_FOUND and not outcome.check_failed:
                            found = 1
                        if outcome.contacts is not None:
                            _bump(stats, "contacts_added", outcome.contacts.added)
                            _bump(stats, "contacts_known", outcome.contacts.known)
                            if outcome.contacts.site_url:
                                _bump(stats, "sites_read")
                        if outcome.warnings:
                            _bump(stats, "site_errors")
                        errors = 1 if outcome.errors else 0
                        _bump(stats, "errors", errors)
                        level = (EventLevel.ERROR if outcome.errors else
                                 EventLevel.WARNING if outcome.warnings else EventLevel.INFO)
                    ctx.event(describe(outcome), level=level)

                ctx.checkpoint(
                    cursor={"next": index + 1, "stats": stats},
                    progress_done=index + 1, found=found, processed=processed, errors=errors,
                )
            checked = int(stats.get("checked", 0))
            if checked and int(stats.get("check_failed", 0)) >= checked:
                raise JobFailed("Жодна перевірка не вдалася. Деталі в журналі завдання")
        finally:
            for closable in (engine, collector):
                close = getattr(closable, "close", None)
                if callable(close):
                    close()

    return handle
