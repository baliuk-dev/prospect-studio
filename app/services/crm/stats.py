"""CRM numbers for the dashboard, computed from the database on every request."""
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Optional

from sqlalchemy import case, func, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import query_cache
from app.models import Business, Reminder
from app.models.crm import CrmStatus, Priority
from app.models.mixins import utcnow
from app.schemas.crm import CountItem, CrmSummary
from app.services.crm.activity import recent_activity
from app.services.crm.common import live_conditions
from app.services.crm.timeutil import day_bounds

logger = logging.getLogger(__name__)

REQUIRED_TABLES = ("businesses", "reminders", "activity_log", "interactions")
UPCOMING_DAYS = 7


def count_by(db: Session, column, conditions: list) -> dict:
    """value -> number of leads matching `conditions` (one GROUP BY query).

    Shared by the dashboard and the reports (stage 8), so the same number means the
    same thing on both pages.
    """
    return dict(db.execute(select(column, func.count(Business.id))
                           .where(*conditions).group_by(column)).all())


def funnel_numbers(by_status: dict) -> dict:
    """Dashboard / report tiles from count_by(Business.crm_status)."""
    return {
        "total": sum(by_status.values()),
        "new": by_status.get(CrmStatus.NEW, 0),
        "in_work": sum(by_status.get(status, 0) for status in CrmStatus.IN_WORK),
        "interested": by_status.get(CrmStatus.INTERESTED, 0),
        "clients": by_status.get(CrmStatus.CLIENT, 0),
        "rejected": by_status.get(CrmStatus.REJECTED, 0),
        "do_not_contact": by_status.get(CrmStatus.DO_NOT_CONTACT, 0),
    }


@dataclass
class BusinessGroups:
    """Live leads by CRM status, priority and website status, read in one GROUP BY
    (stage 12.3: the dashboard's total, website KPIs, funnel and priorities)."""

    by_status: Counter = field(default_factory=Counter)
    by_priority: Counter = field(default_factory=Counter)
    website: Counter = field(default_factory=Counter)
    total: int = 0

    @classmethod
    def read(cls, db: Session) -> "BusinessGroups":
        """Reused while the businesses table is unchanged (app/database/query_cache.py):
        the dashboard and the CRM summary opened again do not count the base again, and
        any change of a lead (status, priority, website, deletion, merge) counts anew."""
        def compute() -> tuple:
            return tuple(tuple(row) for row in db.execute(
                select(Business.crm_status, Business.priority, Business.website_status,
                       func.count(Business.id))
                .where(*live_conditions())
                .group_by(Business.crm_status, Business.priority, Business.website_status)))

        groups = cls()
        for status, priority, website, count in query_cache.cached(
                db, ("business_groups",), compute, tables=("businesses",)):
            groups.by_status[status] += count
            groups.by_priority[priority] += count
            groups.website[website] += count
            groups.total += count
        return groups


def _sum(condition):
    return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)


def reminder_counts(db: Session, conditions: list, *, tz_offset: Optional[int] = None,
                    now=None) -> dict:
    """Open reminders of the leads matching `conditions`, in one query.

    overdue: due before now; today: from now to the end of the local day (as the
    agenda); upcoming: the next UPCOMING_DAYS local days after today; open: all.
    """
    now = now or utcnow()
    _, tomorrow = day_bounds(now, tz_offset)
    row = db.execute(
        select(
            func.count(Reminder.id),
            _sum(Reminder.due_at < now),
            _sum((Reminder.due_at >= now) & (Reminder.due_at < tomorrow)),
            _sum((Reminder.due_at >= tomorrow)
                 & (Reminder.due_at < tomorrow + timedelta(days=UPCOMING_DAYS))),
        ).join(Business, Business.id == Reminder.business_id)
        .where(*conditions, Reminder.is_done.is_(False))
    ).one()
    return {"open": int(row[0] or 0), "overdue": int(row[1]), "today": int(row[2]),
            "upcoming": int(row[3])}


def crm_summary(db: Session, *, tz_offset: Optional[int] = None,
                activity_limit: int = 10, groups: Optional[BusinessGroups] = None) -> CrmSummary:
    live = live_conditions()
    if groups is None:  # stage 12.3: the same (cached) numbers as the dashboard
        groups = BusinessGroups.read(db)
    by_status, by_priority = dict(groups.by_status), dict(groups.by_priority)
    reminders = reminder_counts(db, live, tz_offset=tz_offset)
    return CrmSummary(
        **funnel_numbers(by_status),
        statuses=[CountItem(key=s, label=CrmStatus.LABELS[s], count=by_status.get(s, 0))
                  for s in CrmStatus.ALL],
        priorities=[CountItem(key=p, label=Priority.LABELS[p], count=by_priority.get(p, 0))
                    for p in reversed(Priority.ALL)],
        overdue_reminders=reminders["overdue"],
        today_reminders=reminders["today"],
        upcoming_reminders=reminders["upcoming"],
        recent_activity=recent_activity(db, limit=activity_limit),
    )


def safe_crm_summary(db: Session, *, tz_offset: Optional[int] = None,
                     tables: Optional[set[str]] = None,
                     business_columns: Optional[set[str]] = None,
                     groups: Optional[BusinessGroups] = None) -> Optional[CrmSummary]:
    """None while the CRM tables (migration 0005) do not exist or cannot be read.
    tables / business_columns: the schema already read by the caller (dashboard)."""
    try:
        if tables is None or business_columns is None:
            inspector = inspect(db.get_bind())
            tables = set(inspector.get_table_names())
            business_columns = ({column["name"] for column in inspector.get_columns("businesses")}
                                if "businesses" in tables else set())
        if not all(name in tables for name in REQUIRED_TABLES):
            return None
        if not {"crm_status", "priority"} <= business_columns:
            return None
        return crm_summary(db, tz_offset=tz_offset, groups=groups)
    except SQLAlchemyError:
        logger.exception("Could not compute the CRM summary")
        db.rollback()
        return None
