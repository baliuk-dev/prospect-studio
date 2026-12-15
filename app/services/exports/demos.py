"""Sheet «Демо-сайти» of the lead export (stage 11.6): the demos of the exported leads,
their public page (address, views, client feedback). Read-only, a few IN (...) queries per
chunk of leads; works on a database without the tables of 11.6 (publication columns stay
empty) and without Demo Studio tables (the sheet stays empty)."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import DemoSite
from app.models.publishing import (
    DemoFeedback,
    DemoPublication,
    FeedbackReaction,
    FeedbackStatus,
    PublicationStatus,
)
from app.services.demo_studio.designs import DESIGNS
from app.services.demo_studio.ownership import demo_tables_ready
from app.services.exports.xlsx import Column
from app.services.publishing.common import page_url, public_base
from app.services.publishing.common import ready as publishing_ready

COLUMNS = [
    Column("ID бізнесу", 10, "int"), Column("Назва бізнесу", 34), Column("ID демо", 9, "int"),
    Column("Назва демо", 34), Column("Дизайн", 18), Column("Створено", 17, "datetime"),
    Column("Змінено", 17, "datetime"), Column("Посилання Demo Studio", 14),
    Column("Публічна сторінка", 24), Column("Адреса сторінки", 46, "url"),
    Column("Переглядів", 11, "int"), Column("Останній перегляд", 17, "datetime"),
    Column("Відгуків", 10, "int"), Column("Остання реакція", 16),
]


@dataclass
class DemoRow:
    demo: DemoSite
    status: Optional[str] = None
    url: Optional[str] = None
    outdated: bool = False
    views: Optional[int] = None
    last_viewed_at: Optional[datetime] = None
    feedback: Optional[int] = None
    last_reaction: Optional[str] = None


@dataclass
class DemoContext:
    demos: bool
    publishing: bool
    base: Optional[str] = None
    rows: int = 0
    by_business: dict = field(default_factory=dict)


def context(db: Session) -> DemoContext:
    demos = demo_tables_ready(db)
    publishing = demos and publishing_ready(db)
    base = public_base(db, get_settings())[0] if publishing else None
    return DemoContext(demos=demos, publishing=publishing, base=base)


def load(db: Session, ctx: DemoContext, ids: list[int]) -> None:
    """ctx.by_business = {business id: [DemoRow]} for one chunk of leads."""
    ctx.by_business = {}
    if not ctx.demos or not ids:
        return
    rows: dict[int, DemoRow] = {}
    for demo in db.scalars(select(DemoSite).where(DemoSite.business_id.in_(ids))
                           .order_by(DemoSite.business_id, DemoSite.id)):
        rows[demo.id] = DemoRow(demo=demo)
        ctx.by_business.setdefault(demo.business_id, []).append(rows[demo.id])
    if not ctx.publishing or not rows:
        return
    demo_ids = list(rows)
    for pub in db.scalars(select(DemoPublication)
                          .where(DemoPublication.demo_site_id.in_(demo_ids))):
        row = rows[pub.demo_site_id]
        row.status = pub.status
        row.views = pub.views_count
        row.last_viewed_at = pub.last_viewed_at
        if pub.status == PublicationStatus.PUBLISHED:
            row.url = page_url(ctx.base, pub.token)
            row.outdated = pub.demo_revision < row.demo.revision
    live = [DemoFeedback.demo_site_id.in_(demo_ids), DemoFeedback.status != FeedbackStatus.SPAM]
    for demo_id, count in db.execute(select(DemoFeedback.demo_site_id, func.count())
                                     .where(*live).group_by(DemoFeedback.demo_site_id)):
        rows[demo_id].feedback = count
    for demo_id, reaction in db.execute(
            select(DemoFeedback.demo_site_id, DemoFeedback.reaction).where(*live)
            .order_by(DemoFeedback.received_at, DemoFeedback.id)):
        rows[demo_id].last_reaction = reaction  # the latest one wins


def values(business_id: int, business_name: str, row: DemoRow,
           local: Callable[[Optional[datetime]], Optional[datetime]],
           publishing: bool) -> list:
    demo = row.demo
    design = DESIGNS.get(demo.design_system)
    if not publishing:
        page = "Потрібне оновлення бази (1.6.0)"
    elif row.status is None:
        page = "Не опубліковано"
    else:
        page = PublicationStatus.LABELS.get(row.status, row.status)
        if row.outdated:
            page += " (є новіші зміни)"
    return [
        business_id, business_name, demo.id, demo.title,
        design.label if design else demo.design_system, local(demo.created_at),
        local(demo.updated_at), "Увімкнено" if demo.is_public else "Вимкнено", page, row.url,
        row.views, local(row.last_viewed_at), row.feedback if publishing else None,
        FeedbackReaction.LABELS.get(row.last_reaction, row.last_reaction)
        if row.last_reaction else None,
    ]
