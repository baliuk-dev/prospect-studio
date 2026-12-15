"""Store, list and mark notifications. dedupe_key makes every event notify only once."""
from datetime import timedelta
from typing import Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.mixins import utcnow
from app.models.sequences import Notification, NotificationKind
from app.schemas.sequences import MarkRead, NotificationFeed, NotificationOut
from app.services.notify import channels
from app.services.sequences.common import ensure_ready, ready
from app.workers.timeutil import as_utc

KEEP_DAYS = 30
KEEP_ROWS = 1000


def notify(db: Session, *, kind: str, title: str, body: Optional[str] = None,
           url: Optional[str] = None, business_id: Optional[int] = None,
           dedupe_key: Optional[str] = None) -> Optional[Notification]:
    """Add a notification (inside the caller's transaction). None = already notified or
    the database is older than 0011."""
    if not ready(db):
        return None
    if dedupe_key is not None and db.scalar(
            select(Notification.id).where(Notification.dedupe_key == dedupe_key)):
        return None
    item = Notification(kind=kind, title=title[:200], body=(body or None) and body[:1000],
                        url=url, business_id=business_id, dedupe_key=dedupe_key,
                        created_at=utcnow())
    try:
        with db.begin_nested():
            db.add(item)
            db.flush()
    except IntegrityError:  # the same event from another thread meanwhile
        return None
    item.channels = ",".join(channels.dispatch(item))[:200] or "browser"
    return item


def notification_out(item: Notification) -> NotificationOut:
    return NotificationOut(id=item.id, kind=item.kind,
                           kind_label=NotificationKind.LABELS.get(item.kind, item.kind),
                           title=item.title, body=item.body, url=item.url,
                           business_id=item.business_id, created_at=as_utc(item.created_at),
                           read_at=as_utc(item.read_at))


def feed(db: Session, *, limit: int = 20, unread_only: bool = False) -> NotificationFeed:
    ensure_ready(db)
    query = select(Notification)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    items = list(db.scalars(query.order_by(Notification.id.desc()).limit(limit)))
    unread = db.scalar(select(func.count(Notification.id))
                       .where(Notification.read_at.is_(None))) or 0
    latest = db.scalar(select(func.max(Notification.id))) or 0
    return NotificationFeed(items=[notification_out(i) for i in items], unread=unread,
                            latest_id=latest, poll_seconds=get_settings().notify_poll_seconds)


def mark_read(db: Session, data: MarkRead) -> int:
    ensure_ready(db)
    statement = update(Notification).where(Notification.read_at.is_(None))
    if not data.all:
        if not data.ids:
            return 0
        statement = statement.where(Notification.id.in_(data.ids))
    result = db.execute(statement.values(read_at=utcnow())
                        .execution_options(synchronize_session=False))
    db.commit()
    return result.rowcount or 0


def prune(db: Session) -> int:
    """Read notifications older than KEEP_DAYS and anything beyond the newest KEEP_ROWS."""
    removed = db.execute(delete(Notification).where(
        Notification.read_at.is_not(None),
        Notification.created_at < utcnow() - timedelta(days=KEEP_DAYS))).rowcount or 0
    border = db.scalar(select(Notification.id).order_by(Notification.id.desc())
                       .offset(KEEP_ROWS).limit(1))
    if border is not None:
        removed += db.execute(delete(Notification).where(Notification.id <= border)).rowcount or 0
    return removed
