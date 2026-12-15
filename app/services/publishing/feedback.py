"""Client feedback from the public demo server (stage 11.6).

The public server stores feedback and view counts in its own feedback.db. The app imports
that file (by the notification thread every minute while the worker runs, and when the
feedback list or a publication is opened): new rows become demo_feedback rows with status
NEW and a "client replied" notification; the imported rows are deleted from feedback.db
(the dedupe by remote_uid makes a repeated import harmless). Everything read from that
file is treated as untrusted input: values are checked and cut to their limits again.

Feedback stays a suggestion until the person reviews it: "accept" records it as an
inbound interaction of the lead (channel "other", the outcome from the reaction), which
also stops the lead's sequences like any reply; "spam" hides it. Nothing is sent back.
"""
import logging
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.models import Business, DemoSite
from app.models.communications import Channel, Outcome
from app.models.crm import ActivityEntity
from app.models.mixins import utcnow
from app.models.publishing import (
    DemoFeedback,
    DemoPublication,
    FeedbackReaction,
    FeedbackStatus,
)
from app.models.sequences import NotificationKind
from app.public_server import layout
from app.schemas.comms import OutreachCreate
from app.schemas.publishing import FeedbackAccept, FeedbackList, FeedbackOut, ImportOut
from app.services.comms.outreach import log_outreach, suggested_status
from app.services.crm import activity
from app.services.notify.service import notify
from app.services.publishing import sites
from app.services.publishing.common import ensure_ready, ready
from app.services.publishing.service import sync
from app.workers.timeutil import as_utc

logger = logging.getLogger(__name__)

BATCH = 500
THROTTLE = 20.0
FEEDBACK_URL = "/demo-studio/feedback"
OUTCOMES = {FeedbackReaction.LIKE: Outcome.INTERESTED,
            FeedbackReaction.CHANGES: Outcome.REPLIED,
            FeedbackReaction.NO: Outcome.NOT_INTERESTED}
_UID = re.compile(r"^[0-9a-f]{16,64}$")
_lock = threading.Lock()
_last: dict[str, float] = {}


def _text(value, limit: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()[:limit]
    return text or None


def _moment(value) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return utcnow()
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return min(parsed.astimezone(timezone.utc), utcnow())


def import_feedback(db: Session, settings: Settings) -> ImportOut:
    """Bring new feedback and view counts from feedback.db into the database."""
    if not ready(db):
        return ImportOut()
    removed = sync(db, settings)
    try:
        conn = layout.connect(sites.root(settings), create=False)
    except sqlite3.Error:
        logger.exception("feedback.db of the public server cannot be opened")
        return ImportOut(removed_sites=removed)
    if conn is None:
        return ImportOut(removed_sites=removed)
    new = viewed = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute("SELECT uid, token, reaction, comment, name, contact, created_at "
                            "FROM feedback ORDER BY created_at LIMIT ?", (BATCH,)).fetchall()
        views = conn.execute("SELECT token, day, count, last_at FROM views").fetchall()
        tokens = {row[1] for row in rows} | {row[0] for row in views}
        publications = {p.token: p for p in db.scalars(
            select(DemoPublication).where(DemoPublication.token.in_(list(tokens)[:5000])))}
        uids = [row[0] for row in rows if isinstance(row[0], str) and _UID.match(row[0])]
        known = set(db.scalars(select(DemoFeedback.remote_uid)
                               .where(DemoFeedback.remote_uid.in_(uids)))) if uids else set()
        names: dict[int, str] = {}
        for uid, token, reaction, comment, name, contact, created_at in rows:
            publication = publications.get(token)
            if publication is None or not isinstance(uid, str) or not _UID.match(uid) \
                    or uid in known or reaction not in FeedbackReaction.ALL:
                continue
            known.add(uid)
            item = DemoFeedback(
                remote_uid=uid, publication_id=publication.id,
                demo_site_id=publication.demo_site_id, business_id=publication.business_id,
                reaction=reaction, comment=_text(comment, layout.MAX_COMMENT),
                name=_text(name, layout.MAX_NAME), contact=_text(contact, layout.MAX_CONTACT),
                received_at=_moment(created_at), imported_at=utcnow(),
                status=FeedbackStatus.NEW)
            db.add(item)
            new += 1
            if publication.business_id not in names:
                names[publication.business_id] = db.scalar(
                    select(Business.name).where(Business.id == publication.business_id)) or ""
            body = FeedbackReaction.LABELS[reaction]
            if item.comment:
                body += f": {item.comment[:300]}"
            notify(db, kind=NotificationKind.REPLY,
                   title=f"Відгук на демо: {names[publication.business_id]}", body=body,
                   url=FEEDBACK_URL, business_id=publication.business_id,
                   dedupe_key=f"feedback:{uid}")
        for token, _day, count, last_at in views:
            publication = publications.get(token)
            if publication is None or not isinstance(count, int) or count <= 0:
                continue
            publication.views_count = (publication.views_count or 0) + min(count, 10**6)
            moment = _moment(last_at)
            last = as_utc(publication.last_viewed_at)
            if last is None or moment > last:
                publication.last_viewed_at = moment
            viewed += count
        db.commit()
        for start in range(0, len(rows), 200):
            chunk = [row[0] for row in rows[start:start + 200]]
            conn.execute(f"DELETE FROM feedback WHERE uid IN ({','.join('?' * len(chunk))})",
                         chunk)
        for token, day, _count, _last_at in views:
            conn.execute("DELETE FROM views WHERE token = ? AND day = ?", (token, day))
        conn.execute("COMMIT")
    except Exception:
        db.rollback()
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        logger.exception("Import of public feedback failed; will retry")
        return ImportOut(removed_sites=removed)
    finally:
        conn.close()
    if new:
        logger.info("Public feedback imported: %s new", new)
    return ImportOut(feedback=new, views=viewed, removed_sites=removed)


def import_if_stale(db: Session, settings: Settings, *, now: Optional[float] = None) -> int:
    """At most one import per THROTTLE seconds per database (the API path)."""
    if not ready(db):
        return 0
    key = str(db.get_bind().url)
    moment = time.monotonic() if now is None else now
    with _lock:
        last = _last.get(key)
        if last is not None and moment - last < THROTTLE:
            return 0
        _last[key] = moment
    return import_feedback(db, settings).feedback


def forget() -> None:
    _last.clear()


# ---------- review ----------

def _out(row: DemoFeedback, business: Business, title: Optional[str]) -> FeedbackOut:
    outcome = OUTCOMES[row.reaction]
    suggested = suggested_status(business.crm_status, outcome) \
        if row.status != FeedbackStatus.ACCEPTED else None
    return FeedbackOut(
        id=row.id, business_id=row.business_id, business_name=business.name,
        crm_status=business.crm_status, demo_site_id=row.demo_site_id, demo_title=title,
        reaction=row.reaction, reaction_label=FeedbackReaction.LABELS[row.reaction],
        comment=row.comment, name=row.name, contact=row.contact,
        received_at=as_utc(row.received_at), imported_at=as_utc(row.imported_at),
        status=row.status, reviewed_at=as_utc(row.reviewed_at),
        interaction_id=row.interaction_id, outcome=outcome, suggested_status=suggested)


def list_feedback(db: Session, settings: Settings, *, status: str = FeedbackStatus.NEW,
                  business_id: Optional[int] = None, limit: int = 50,
                  offset: int = 0) -> FeedbackList:
    ensure_ready(db)
    imported = import_if_stale(db, settings)
    conditions = [DemoFeedback.status == status]
    if business_id is not None:
        conditions.append(DemoFeedback.business_id == business_id)
    total = db.scalar(select(func.count(DemoFeedback.id)).where(*conditions)) or 0
    rows = db.execute(
        select(DemoFeedback, Business, DemoSite.title)
        .join(Business, Business.id == DemoFeedback.business_id)
        .outerjoin(DemoSite, DemoSite.id == DemoFeedback.demo_site_id)
        .where(*conditions).order_by(DemoFeedback.id.desc()).limit(limit).offset(offset)).all()
    count_conditions = [] if business_id is None else [DemoFeedback.business_id == business_id]
    counts = {key: 0 for key in FeedbackStatus.ALL}
    for key, count in db.execute(select(DemoFeedback.status, func.count(DemoFeedback.id))
                                 .where(*count_conditions).group_by(DemoFeedback.status)):
        counts[key] = count
    return FeedbackList(items=[_out(row, business, title) for row, business, title in rows],
                        total=total, counts=counts, imported=imported)


def _get(db: Session, feedback_id: int) -> DemoFeedback:
    ensure_ready(db)
    row = db.get(DemoFeedback, feedback_id)
    if row is None:
        raise NotFoundError("Відгук не знайдено")
    return row


def _single(db: Session, row: DemoFeedback) -> FeedbackOut:
    business = db.get(Business, row.business_id)
    title = db.scalar(select(DemoSite.title).where(DemoSite.id == row.demo_site_id)) \
        if row.demo_site_id else None
    return _out(row, business, title)


def compose(row: DemoFeedback, title: Optional[str]) -> str:
    lines = [f"Відгук на демо{f' «{title}»' if title else ''} з публічної сторінки: "
             f"{FeedbackReaction.LABELS[row.reaction]}."]
    if row.comment:
        lines.append(f"Коментар: {row.comment}")
    if row.name:
        lines.append(f"Ім'я: {row.name}")
    if row.contact:
        lines.append(f"Контакт для відповіді: {row.contact}")
    return "\n".join(lines)


def accept(db: Session, settings: Settings, feedback_id: int,
           data: FeedbackAccept) -> FeedbackOut:
    row = _get(db, feedback_id)
    if row.status == FeedbackStatus.ACCEPTED:
        raise ConflictError("Цей відгук уже прийнято", code="already_accepted")
    title = db.scalar(select(DemoSite.title).where(DemoSite.id == row.demo_site_id)) \
        if row.demo_site_id else None
    row.status = FeedbackStatus.ACCEPTED
    row.reviewed_at = utcnow()
    try:
        result = log_outreach(db, row.business_id, OutreachCreate(
            channel=Channel.OTHER, direction="INBOUND", outcome=OUTCOMES[row.reaction],
            text=compose(row, title), occurred_at=as_utc(row.received_at),
            crm_status=data.crm_status), settings, None)
    except Exception:
        db.rollback()
        raise
    row.interaction_id = result.interaction.id
    activity.log(db, row.business_id, ActivityEntity.DEMO, "feedback_accepted",
                 entity_id=row.demo_site_id, new=title or "демо")
    db.commit()
    return _single(db, row)


def set_status(db: Session, feedback_id: int, status: str) -> FeedbackOut:
    row = _get(db, feedback_id)
    if row.status == FeedbackStatus.ACCEPTED:
        raise ConflictError("Прийнятий відгук уже записано в історію ліда",
                            code="already_accepted")
    row.status = status
    row.reviewed_at = utcnow() if status != FeedbackStatus.NEW else None
    db.commit()
    return _single(db, row)
