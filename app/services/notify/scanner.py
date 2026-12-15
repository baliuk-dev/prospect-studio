"""Turn due sequence steps and reminders into notifications.

scan() is idempotent (dedupe keys): the background NotifyRunner calls it every
NOTIFY_SCAN_SECONDS while the worker is on, and the notifications API calls it at most
every THROTTLE seconds, so notifications also appear without the background thread.
Only events of the last LOOKBACK are notified: after a long break the backlog is in
"My day", not in a burst of notifications.
"""
import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Business, Reminder
from app.models.communications import Channel
from app.models.crm import CrmStatus
from app.models.mixins import utcnow
from app.models.sequences import (
    EnrollmentStatus,
    NotificationKind,
    Sequence,
    SequenceEnrollment,
)
from app.services.crm.common import live_conditions
from app.services.notify.service import notify, prune
from app.services.sequences.common import ready
from app.services.sequences.engine import reconcile, steps_of
from app.workers.timeutil import as_utc

logger = logging.getLogger(__name__)

LOOKBACK = timedelta(days=2)
CAP = 50
THROTTLE = 30.0
_last_scan: dict[str, float] = {}
_lock = threading.Lock()


def step_url(business_id: int, channel: Optional[str], template_id: Optional[int]) -> str:
    params = {}
    if channel:
        params["channel"] = channel
    if template_id:
        params["template"] = template_id
    query = f"?{urlencode(params)}" if params else ""
    return f"/leads/{business_id}{query}#cm-connect"


def scan(db: Session, now: Optional[datetime] = None) -> int:
    """New notifications created (0 before migration 0011)."""
    if not ready(db):
        return 0
    now = now or utcnow()
    reconcile(db)
    created = 0
    rows = db.execute(
        select(SequenceEnrollment, Business.name, Sequence.name)
        .join(Business, Business.id == SequenceEnrollment.business_id)
        .join(Sequence, Sequence.id == SequenceEnrollment.sequence_id)
        .where(SequenceEnrollment.status == EnrollmentStatus.ACTIVE,
               SequenceEnrollment.next_due_at <= now,
               SequenceEnrollment.next_due_at >= now - LOOKBACK,
               Business.crm_status != CrmStatus.DO_NOT_CONTACT, *live_conditions())
        .order_by(SequenceEnrollment.next_due_at).limit(CAP)).all()
    steps = steps_of(db, {row.sequence_id for row, _, _ in rows})
    for row, lead_name, sequence_name in rows:
        items = steps[row.sequence_id]
        if row.step_index >= len(items):
            continue
        step = items[row.step_index]
        made = notify(
            db, kind=NotificationKind.STEP, title=f"Крок послідовності: {lead_name}",
            body=(f"«{sequence_name}», крок {row.step_index + 1} з {len(items)} "
                  f"({Channel.LABELS.get(step.channel, step.channel)}): {step.title}"),
            url=step_url(row.business_id, step.channel, step.template_id),
            business_id=row.business_id, dedupe_key=f"step:{row.id}:{row.step_index}")
        created += made is not None
    reminders = db.execute(
        select(Reminder, Business.name)
        .join(Business, Business.id == Reminder.business_id)
        .where(Reminder.is_done.is_(False), Reminder.due_at <= now,
               Reminder.due_at >= now - LOOKBACK,
               Business.crm_status != CrmStatus.DO_NOT_CONTACT, *live_conditions())
        .order_by(Reminder.due_at).limit(CAP)).all()
    for reminder, lead_name in reminders:
        due = as_utc(reminder.due_at)
        made = notify(
            db, kind=NotificationKind.REMINDER, title=f"Нагадування: {lead_name}",
            body=reminder.text, url=f"/leads/{reminder.business_id}",
            business_id=reminder.business_id,
            dedupe_key=f"reminder:{reminder.id}:{due:%Y%m%d%H%M}")
        created += made is not None
    prune(db)
    db.commit()
    return created


def scan_if_stale(db: Session, *, key: str, now: Optional[float] = None) -> int:
    """At most one scan per THROTTLE seconds per database (the API path)."""
    moment = time.monotonic() if now is None else now
    with _lock:
        last = _last_scan.get(key)
        if last is not None and moment - last < THROTTLE:
            return 0
        _last_scan[key] = moment
    return scan(db)


def forget() -> None:
    _last_scan.clear()


class NotifyRunner:
    """A daemon thread that calls scan() every `interval` seconds."""

    def __init__(self, session_factory: sessionmaker, *, interval: float = 60.0,
                 start_delay: float = 5.0) -> None:
        self.session_factory = session_factory
        self.interval = interval
        self.start_delay = start_delay
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="notify-runner", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self._thread = None

    def run_once(self) -> int:
        try:
            with self.session_factory() as db:
                created = scan(db)
        except Exception:  # noqa: BLE001 - keep the thread alive
            logger.exception("Notification scan failed; will retry")
            return 0
        self.import_public_feedback()
        return created

    def import_public_feedback(self) -> None:
        """Stage 11.6: feedback and views from the public demo server (no-op without it)."""
        from app.core.config import get_settings
        from app.services.publishing.feedback import import_feedback  # late: heavy imports

        try:
            with self.session_factory() as db:
                import_feedback(db, get_settings())
        except Exception:  # noqa: BLE001 - keep the thread alive
            logger.exception("Import of public feedback failed; will retry")

    def _loop(self) -> None:
        if self._stop.wait(self.start_delay):
            return
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(self.interval)
