"""Publishing a demo on the public demo server (stage 11.6).

publish: the saved demo (never an unsaved editor state) is exported exactly like the ZIP
(render mode "export": only what the page shows from the demo's own copy of the business
data — no CRM status, notes, interactions or ids) into sites/{token}/. Publishing again
updates the same address; after "unpublish" the folder is removed at once and a later
publication gets a new token, so an old link never comes back. A lead that asked not to
be contacted cannot be published (409 do_not_contact). Nothing is exposed to the internet
by the app: the public server and a tunnel are started by the person (README).
"""
import logging
import secrets
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ConflictError
from app.models import Business, DemoSite
from app.models.crm import ActivityEntity, CrmStatus
from app.models.mixins import utcnow
from app.models.publishing import (
    DemoFeedback,
    DemoPublication,
    FeedbackStatus,
    PublicationStatus,
)
from app.schemas.publishing import PublicationList, PublicationOut, PublicationRow
from app.services.crm import activity
from app.services.demo_studio.export import site_bundle
from app.services.publishing import sites
from app.services.publishing.client_link import for_demo
from app.services.publishing.common import ensure_ready, page_url, ready
from app.services.publishing.status import server_status
from app.workers.timeutil import as_utc

logger = logging.getLogger(__name__)
TOKEN_BYTES = 32
DNC_MESSAGE = "Бізнес просив не контактувати: публікувати демо для нього не можна"


class PublishFailedError(AppError):
    status_code = 500
    code = "publish_failed"


def new_token(db: Session) -> str:
    for _ in range(5):
        token = secrets.token_urlsafe(TOKEN_BYTES)
        if not db.scalar(select(DemoPublication.id).where(DemoPublication.token == token)):
            return token
    raise RuntimeError("could not make a unique token")  # practically impossible


def get_publication(db: Session, demo_id: int) -> Optional[DemoPublication]:
    return db.scalar(select(DemoPublication).where(DemoPublication.demo_site_id == demo_id))


def _feedback_counts(db: Session, publication_ids: list[int]) -> dict[int, tuple[int, int]]:
    if not publication_ids:
        return {}
    rows = db.execute(
        select(DemoFeedback.publication_id, DemoFeedback.status, func.count(DemoFeedback.id))
        .where(DemoFeedback.publication_id.in_(publication_ids))
        .group_by(DemoFeedback.publication_id, DemoFeedback.status))
    out: dict[int, list[int]] = {}
    for pid, status, count in rows:
        item = out.setdefault(pid, [0, 0])
        item[1] += count
        if status == FeedbackStatus.NEW:
            item[0] += count
    return {pid: (new, total) for pid, (new, total) in out.items()}


def publication_out(db: Session, settings: Settings, demo: DemoSite) -> PublicationOut:
    ensure_ready(db)
    row = get_publication(db, demo.id)
    server = server_status(db, settings)
    business = db.get(Business, demo.business_id)
    blocked = DNC_MESSAGE if business is not None \
        and business.crm_status == CrmStatus.DO_NOT_CONTACT else None
    link = for_demo(db, settings, demo)
    if row is None:
        return PublicationOut(demo_site_id=demo.id, state="none", server=server,
                              blocked_reason=blocked, business_id=demo.business_id,
                              client_link=link)
    new, total = _feedback_counts(db, [row.id]).get(row.id, (0, 0))
    published = row.status == PublicationStatus.PUBLISHED
    return PublicationOut(
        demo_site_id=demo.id, state="published" if published else "unpublished",
        url=page_url(server.base_url, row.token) if published else None,
        published_at=as_utc(row.published_at), updated_at=as_utc(row.updated_at),
        unpublished_at=as_utc(row.unpublished_at), feedback_enabled=row.feedback_enabled,
        outdated=published and row.demo_revision != demo.revision,
        files_present=published and sites.site_present(settings, row.token),
        views_count=row.views_count, last_viewed_at=as_utc(row.last_viewed_at),
        feedback_new=new, feedback_total=total, blocked_reason=blocked, server=server,
        business_id=demo.business_id, client_link=link)


def publish(db: Session, settings: Settings, demo: DemoSite, *,
            feedback_enabled: bool = True) -> PublicationOut:
    """Publish the saved demo, or update its published page (same address)."""
    ensure_ready(db)
    business = db.get(Business, demo.business_id)
    if business is not None and business.crm_status == CrmStatus.DO_NOT_CONTACT:
        raise ConflictError(DNC_MESSAGE, code="do_not_contact")
    row = get_publication(db, demo.id)
    now = utcnow()
    first = row is None or row.status != PublicationStatus.PUBLISHED
    token = new_token(db) if first else row.token
    published_at = now if first else as_utc(row.published_at)
    bundle = site_bundle(db, settings, demo)
    try:
        sites.write_site(settings, token, bundle, feedback=feedback_enabled,
                         revision=demo.revision, published_at=published_at)
    except (sites.PublishFilesError, ValueError) as exc:
        raise PublishFailedError("Не вдалося записати файли публічної сторінки. Подробиці — "
                                 "у журналі застосунку.") from exc
    if row is None:
        row = DemoPublication(demo_site_id=demo.id, business_id=demo.business_id,
                              views_count=0)
        db.add(row)
    row.token = token
    row.status = PublicationStatus.PUBLISHED
    row.business_id = demo.business_id
    row.feedback_enabled = feedback_enabled
    row.demo_revision = demo.revision
    row.published_at = published_at
    row.unpublished_at = None
    row.updated_at = now
    activity.log(db, demo.business_id, ActivityEntity.DEMO,
                 "published" if first else "republished", entity_id=demo.id, new=demo.title)
    try:
        db.commit()
    except Exception:
        db.rollback()
        if first:
            sites.remove_site(settings, token)
        raise
    logger.info("Demo site %s: %s on the public server", demo.id,
                "published" if first else "updated")
    return publication_out(db, settings, demo)


def set_feedback(db: Session, settings: Settings, demo: DemoSite,
                 enabled: bool) -> PublicationOut:
    ensure_ready(db)
    row = get_publication(db, demo.id)
    if row is None or row.status != PublicationStatus.PUBLISHED:
        raise ConflictError("Демо не опубліковане", code="not_published")
    if not sites.set_feedback_flag(settings, row.token, enabled):
        raise ConflictError("Файлів публічної сторінки немає: опублікуй демо ще раз",
                            code="files_missing")
    row.feedback_enabled = enabled
    db.commit()
    return publication_out(db, settings, demo)


def _unpublish_row(db: Session, settings: Settings, row: DemoPublication, *,
                   log_title: Optional[str]) -> None:
    row.status = PublicationStatus.UNPUBLISHED
    row.unpublished_at = utcnow()
    if log_title is not None:
        activity.log(db, row.business_id, ActivityEntity.DEMO, "unpublished",
                     entity_id=row.demo_site_id, new=log_title)


def unpublish(db: Session, settings: Settings, demo: DemoSite) -> PublicationOut:
    ensure_ready(db)
    row = get_publication(db, demo.id)
    if row is None or row.status != PublicationStatus.PUBLISHED:
        return publication_out(db, settings, demo)
    from app.services.publishing.feedback import import_feedback  # late: feedback -> service

    import_feedback(db, settings)  # the last feedback and views of this page are kept
    db.refresh(row)
    token = row.token
    _unpublish_row(db, settings, row, log_title=demo.title)
    db.commit()
    sites.remove_site(settings, token)
    logger.info("Demo site %s: removed from the public server", demo.id)
    return publication_out(db, settings, demo)


def tokens_of_demo(db: Session, demo_id: int) -> list[str]:
    """Tokens to remove when a demo is deleted (called before the delete)."""
    if not ready(db):
        return []
    return list(db.scalars(select(DemoPublication.token).where(
        DemoPublication.demo_site_id == demo_id,
        DemoPublication.status == PublicationStatus.PUBLISHED)))


def remove_tokens(settings: Settings, tokens: list[str]) -> None:
    for token in tokens:
        sites.remove_site(settings, token)


def sync(db: Session, settings: Settings) -> int:
    """Keep the folder in line with the database: pages of deleted or merged-away leads
    are unpublished, folders without a published row (e.g. after restoring an older
    backup) are removed. Returns the number of removed folders."""
    if not ready(db):
        return 0
    stale = db.execute(
        select(DemoPublication, Business.is_deleted, Business.merged_into_id)
        .join(Business, Business.id == DemoPublication.business_id)
        .where(DemoPublication.status == PublicationStatus.PUBLISHED,
               (Business.is_deleted.is_(True)) | (Business.merged_into_id.is_not(None)))).all()
    for row, _, _ in stale:
        _unpublish_row(db, settings, row, log_title=None)
    if stale:
        db.commit()
    published = set(db.scalars(select(DemoPublication.token).where(
        DemoPublication.status == PublicationStatus.PUBLISHED)))
    removed = 0
    for token in sites.folder_tokens(settings):
        if token not in published:
            sites.remove_site(settings, token)
            removed += 1
    if removed:
        logger.info("Public site folder: %s folders without a publication removed", removed)
    return removed


def list_publications(db: Session, settings: Settings) -> PublicationList:
    ensure_ready(db)
    server = server_status(db, settings)
    rows = db.execute(
        select(DemoPublication, DemoSite.title, DemoSite.revision, Business.name)
        .join(DemoSite, DemoSite.id == DemoPublication.demo_site_id)
        .join(Business, Business.id == DemoPublication.business_id)
        .where(DemoPublication.status == PublicationStatus.PUBLISHED)
        .order_by(DemoPublication.updated_at.desc()).limit(500)).all()
    counts = _feedback_counts(db, [row.id for row, *_ in rows])
    items = [PublicationRow(
        demo_site_id=row.demo_site_id, demo_title=title, business_id=row.business_id,
        business_name=name, url=page_url(server.base_url, row.token),
        published_at=as_utc(row.published_at), updated_at=as_utc(row.updated_at),
        outdated=row.demo_revision != revision, feedback_enabled=row.feedback_enabled,
        views_count=row.views_count, last_viewed_at=as_utc(row.last_viewed_at),
        feedback_new=counts.get(row.id, (0, 0))[0]) for row, title, revision, name in rows]
    return PublicationList(items=items, server=server)

