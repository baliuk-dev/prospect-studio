"""Lead list (filters, search, sorting, pagination), card, edits and bulk actions.

Data integrity:
- every status / priority change is a conditional UPDATE ... WHERE value = <read
  value>, so a change made meanwhile (another tab, a bulk action) is never lost
  silently: a single change fails with 409, a bulk change re-reads that row once;
- each actual change writes one activity_log row (old -> new, time);
- a bulk action is one transaction; DO_NOT_CONTACT leads are skipped and counted;
- CRM changes never touch website_status or the verification history.
"""
import json
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import Select, case, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, ValidationAppError
from app.database import query_cache
from app.models import (
    Business,
    BusinessSource,
    BusinessTag,
    Category,
    Contact,
    Interaction,
    LeadScore,
    Reminder,
)
from app.models.business import ContactSource, ContactType
from app.models.crm import ActivityEntity, CrmStatus, Priority
from app.models.mixins import utcnow
from app.models.scoring import ScoreTier
from app.models.verification import WebsiteStatus
from app.schemas.crm import (
    BulkReminderResult,
    BulkResult,
    LeadCreate,
    LeadDetail,
    LeadIdsResponse,
    LeadList,
    LeadRow,
    LeadUpdate,
    SourceOut,
)
from app.schemas.verification import MAX_BATCH_BUSINESSES, UNCHECKED
from app.services.contacts.base import ContactMethod, FoundContact
from app.services.contacts.store import add_contacts
from app.services.crm import activity
from app.services.crm.common import get_lead, live_conditions
from app.services.crm.contacts import (
    contact_out,
    list_contacts,
    normalize_contact,
    pick_main,
)
from app.services.crm.interactions import list_interactions
from app.services.crm.reminders import list_reminders, reminder_out
from app.services.crm.rules import close_open_reminders
from app.services.crm.tags import tags_for
from app.services.crm.timeutil import day_bounds
from app.services.deduplication.normalize import normalize_name
from app.services.scoring import service as scoring
from app.services.scoring import tracking as score_tracking
from app.services.sequences import engine as sequence_engine
from app.services.verification.views import business_rows
from app.workers.timeutil import as_utc

CHUNK = 500
ACTIONS = ("overdue", "today", "planned", "none")
INTERACTIONS = ("none", "any", "recent", "stale")
CONTACT_FILTERS = ("phone", "email", "social", "any", "none")
SORTS = ("name", "city", "created", "updated", "status", "priority", "last_interaction",
         "next_action", "score")
SCORE_TIERS = (*ScoreTier.ALL, ScoreTier.NONE)  # NONE: not scored yet
IN_WORK = "IN_WORK"  # status filter value: every "in work" stage
RECENT_DAYS = 7
STALE_DAYS = 30
SOCIAL_TYPES = (ContactType.INSTAGRAM, ContactType.FACEBOOK, ContactType.TELEGRAM,
                ContactType.TIKTOK, ContactType.OTHER)
# Stage 12.3: the tables the lead counters read (app/database/query_cache.py).
COUNT_TABLES = ("businesses", "contacts", "interactions", "reminders", "lead_scores",
                "business_tags", "tags", "categories", "business_sources")


@dataclass
class LeadFilters:
    q: Optional[str] = None
    crm_status: list[str] = field(default_factory=list)
    priority: list[str] = field(default_factory=list)
    website_status: Optional[str] = None
    category_id: Optional[int] = None
    city: Optional[str] = None
    action: Optional[str] = None
    interaction: Optional[str] = None
    contact: Optional[str] = None
    tz_offset: Optional[int] = None
    # Stage 8 (reports and export): region and the lead's creation period, UTC [from, to).
    region: Optional[str] = None
    created_from: Optional[datetime] = None
    created_to: Optional[datetime] = None
    # Stage 11.1: lead score and tags (any of the tags; untagged = without any tag).
    score_tier: list[str] = field(default_factory=list)
    score_min: Optional[int] = None
    tags: list[int] = field(default_factory=list)
    untagged: bool = False
    # Stage 12.4: the leads a Lead Finder search found (business_sources.job_id: the
    # latest search that returned the business; merged duplicates are not listed).
    job_id: Optional[int] = None

    def uses_stage_11(self) -> bool:
        return bool(self.score_tier or self.score_min is not None or self.tags or self.untagged)


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _last_interaction():
    return (select(func.max(Interaction.occurred_at))
            .where(Interaction.business_id == Business.id)
            .correlate(Business).scalar_subquery())


def _next_due():
    return (select(func.min(Reminder.due_at))
            .where(Reminder.business_id == Business.id, Reminder.is_done.is_(False))
            .correlate(Business).scalar_subquery())


def _open_reminders(*conditions):
    return select(Reminder.business_id).where(Reminder.is_done.is_(False), *conditions)


def _score():
    return (select(LeadScore.score).where(LeadScore.business_id == Business.id)
            .correlate(Business).scalar_subquery())


def _search(q: str):
    """Name (Cyrillic or Latin, normalised like name_normalized), phone digits, e-mail/URL."""
    text = q.strip()
    if not text:
        return None
    conditions = []
    name = normalize_name(text)
    if name:
        conditions.append(Business.name_normalized.like(f"%{_escape_like(name)}%", escape="\\"))
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 4 and not re.search(r"[^\d\s()+\-.]", text):
        conditions.append(Business.id.in_(select(Contact.business_id).where(
            Contact.type == ContactType.PHONE, Contact.deleted_at.is_(None),
            Contact.value_normalized.like(f"%{digits}%"))))
    if "@" in text or "." in text or "/" in text:
        needle = _escape_like(text.lower().removeprefix("mailto:").lstrip("@"))
        conditions.append(Business.id.in_(select(Contact.business_id).where(
            Contact.deleted_at.is_(None),
            Contact.value_normalized.like(f"%{needle}%", escape="\\"))))
    return or_(*conditions) if conditions else None


def conditions_for(filters: LeadFilters, *, with_status: bool = True) -> list:
    now = utcnow()
    conditions = live_conditions()
    if filters.q:
        condition = _search(filters.q)
        if condition is not None:
            conditions.append(condition)
    if with_status and filters.crm_status:
        statuses = set()
        for value in filters.crm_status:
            statuses.update(CrmStatus.IN_WORK if value == IN_WORK else (value,))
        conditions.append(Business.crm_status.in_(sorted(statuses)))
    if filters.priority:
        conditions.append(Business.priority.in_(filters.priority))
    if filters.website_status == UNCHECKED:
        conditions.append(Business.website_status.is_(None))
    elif filters.website_status:
        conditions.append(Business.website_status == filters.website_status)
    if filters.category_id:
        conditions.append(Business.category_id == filters.category_id)
    if filters.city:
        conditions.append(Business.city_name == filters.city)
    if filters.region:
        conditions.append(Business.region_name == filters.region)
    if filters.job_id:
        conditions.append(Business.id.in_(select(BusinessSource.business_id)
                                          .where(BusinessSource.job_id == filters.job_id)))
    if filters.created_from is not None:
        conditions.append(Business.created_at >= filters.created_from)
    if filters.created_to is not None:
        conditions.append(Business.created_at < filters.created_to)
    if filters.action == "overdue":
        conditions.append(Business.id.in_(_open_reminders(Reminder.due_at < now)))
    elif filters.action == "today":
        # Same as the agenda: from now to the end of the local day (overdue is separate).
        _, tomorrow = day_bounds(now, filters.tz_offset)
        conditions.append(Business.id.in_(_open_reminders(
            Reminder.due_at >= now, Reminder.due_at < tomorrow)))
    elif filters.action == "planned":
        conditions.append(Business.id.in_(_open_reminders()))
    elif filters.action == "none":
        conditions.append(Business.id.not_in(_open_reminders()))
    if filters.interaction == "none":
        conditions.append(Business.id.not_in(select(Interaction.business_id)))
    elif filters.interaction == "any":
        conditions.append(Business.id.in_(select(Interaction.business_id)))
    elif filters.interaction == "recent":
        conditions.append(Business.id.in_(select(Interaction.business_id).where(
            Interaction.occurred_at >= now - timedelta(days=RECENT_DAYS))))
    elif filters.interaction == "stale":
        # Stage 12.3: one pass over the (business_id, occurred_at) index instead of a
        # correlated max() per lead; the same leads (some interaction, the last one old).
        conditions.append(Business.id.in_(
            select(Interaction.business_id).group_by(Interaction.business_id)
            .having(func.max(Interaction.occurred_at) < now - timedelta(days=STALE_DAYS))))
    if filters.contact:
        live = select(Contact.business_id).where(Contact.deleted_at.is_(None))
        if filters.contact == "phone":
            conditions.append(Business.id.in_(live.where(Contact.type == ContactType.PHONE)))
        elif filters.contact == "email":
            conditions.append(Business.id.in_(live.where(Contact.type == ContactType.EMAIL)))
        elif filters.contact == "social":
            conditions.append(Business.id.in_(live.where(Contact.type.in_(SOCIAL_TYPES))))
        elif filters.contact == "any":
            conditions.append(Business.id.in_(live))
        elif filters.contact == "none":
            conditions.append(Business.id.not_in(live))
    if filters.score_tier:
        tiers = [tier for tier in filters.score_tier if tier in ScoreTier.ALL]
        parts = []
        if tiers:
            parts.append(Business.id.in_(select(LeadScore.business_id)
                                         .where(LeadScore.tier.in_(tiers))))
        if ScoreTier.NONE in filters.score_tier:
            parts.append(Business.id.not_in(select(LeadScore.business_id)))
        if parts:
            conditions.append(or_(*parts))
    if filters.score_min is not None:
        conditions.append(Business.id.in_(select(LeadScore.business_id).where(
            LeadScore.score >= filters.score_min, LeadScore.tier != ScoreTier.EXCLUDED)))
    if filters.tags or filters.untagged:
        parts = []
        if filters.tags:
            parts.append(Business.id.in_(select(BusinessTag.business_id)
                                         .where(BusinessTag.tag_id.in_(filters.tags))))
        if filters.untagged:
            parts.append(Business.id.not_in(select(BusinessTag.business_id)))
        conditions.append(or_(*parts))
    return conditions


def ensure_filters_ready(db: Session, filters: LeadFilters, sort: str = "") -> None:
    """Score / tag filters need migration 0008: a clear 503 instead of a SQL error."""
    if filters.uses_stage_11() or sort == "score":
        scoring.ensure_ready(db)


def _rank(column, values: tuple[str, ...]):
    return case({value: index for index, value in enumerate(values)}, value=column, else_=99)


def _order(statement: Select, sort: str, direction: str) -> Select:
    """Sort key, NULLs always last, then name and id so pages are stable.

    Stage 12.3: NULLS LAST instead of a separate "is null" key, so a key that is a
    subquery (last interaction, next action, score) is computed once per lead, not twice."""
    if sort not in SORTS:
        raise ValidationAppError("Невідоме сортування")
    descending = direction == "desc"
    nullable = None
    if sort == "name":
        key = Business.name_normalized
    elif sort == "city":
        key = nullable = Business.city_name
    elif sort == "created":
        key = Business.created_at
    elif sort == "updated":
        key = Business.updated_at
    elif sort == "status":
        key = _rank(Business.crm_status, CrmStatus.ALL)
    elif sort == "priority":
        key = _rank(Business.priority, Priority.ALL)
    elif sort == "last_interaction":
        key = nullable = _last_interaction()
    elif sort == "score":
        key = nullable = _score()
    else:
        key = nullable = _next_due()
    keys = []
    ordered = key.desc() if descending else key.asc()
    keys.append(ordered.nulls_last() if nullable is not None else ordered)
    if sort != "name":
        keys.append(Business.name_normalized)
    keys.append(Business.id)
    return statement.order_by(*keys)


def order_by_sort(statement: Select, sort: str = "name", direction: str = "asc") -> Select:
    """The lead list's sort order (used by the Excel export, stage 8)."""
    return _order(statement, sort, direction)


def build_rows(db: Session, businesses: list[Business]) -> list[LeadRow]:
    ids = [b.id for b in businesses]
    if not ids:
        return []
    now = utcnow()
    category_ids = {b.category_id for b in businesses if b.category_id}
    names = dict(db.execute(select(Category.id, Category.name_uk)
                            .where(Category.id.in_(category_ids))).all()) if category_ids else {}
    # Stage 12.3: one query for the main contact and the number of contacts.
    live_contacts: dict[int, list[Contact]] = {}
    for contact in db.scalars(select(Contact).where(Contact.business_id.in_(ids),
                                                    Contact.deleted_at.is_(None))):
        live_contacts.setdefault(contact.business_id, []).append(contact)
    mains = {business_id: pick_main(rows) for business_id, rows in live_contacts.items()}
    counts = {business_id: len(rows) for business_id, rows in live_contacts.items()}
    last: dict[int, tuple] = {}
    for business_id, kind, occurred in db.execute(
            select(Interaction.business_id, Interaction.kind, Interaction.occurred_at)
            .where(Interaction.business_id.in_(ids))
            .order_by(Interaction.business_id, Interaction.occurred_at.desc(),
                      Interaction.id.desc())):
        last.setdefault(business_id, (kind, occurred))
    next_action: dict[int, Reminder] = {}
    open_count: dict[int, int] = {}
    for reminder in db.scalars(select(Reminder).where(
            Reminder.business_id.in_(ids), Reminder.is_done.is_(False))
            .order_by(Reminder.due_at, Reminder.id)):
        next_action.setdefault(reminder.business_id, reminder)
        open_count[reminder.business_id] = open_count.get(reminder.business_id, 0) + 1
    scores = scoring.scores_for(db, ids)
    tags = tags_for(db, ids)
    rows = []
    for b in businesses:
        main = mains.get(b.id)
        kind, occurred = last.get(b.id, (None, None))
        nxt = next_action.get(b.id)
        rows.append(LeadRow(
            id=b.id, name=b.name, category_id=b.category_id,
            category_name=names.get(b.category_id) if b.category_id else None,
            city_name=b.city_name, address=b.address, crm_status=b.crm_status,
            priority=b.priority, website_url=b.website_url, website_status=b.website_status,
            website_confidence=b.website_confidence,
            status_is_manual=b.website_status in WebsiteStatus.MANUAL,
            main_contact=contact_out(main) if main else None,
            contacts_count=counts.get(b.id, 0),
            last_interaction_at=as_utc(occurred), last_interaction_kind=kind,
            next_action=reminder_out(nxt, now) if nxt else None,
            open_reminders=open_count.get(b.id, 0),
            created_at=as_utc(b.created_at), updated_at=as_utc(b.updated_at),
            score=scores[b.id][0] if b.id in scores else None,
            score_tier=scores[b.id][1] if b.id in scores else None,
            tags=tags.get(b.id, []),
        ))
    return rows


def depends_on_clock(filters: LeadFilters) -> bool:
    """Filters whose result changes with time alone (now is part of the condition)."""
    return filters.action in ("overdue", "today") or filters.interaction in ("recent", "stale")


def _counts_key(filters: LeadFilters) -> str:
    data = asdict(replace(filters, crm_status=[]))
    if filters.action != "today":
        data.pop("tz_offset")  # only "today" depends on the time zone
    return json.dumps(data, default=str, sort_keys=True, ensure_ascii=False)


def status_counts(db: Session, filters: LeadFilters) -> dict[str, int]:
    """{crm_status: leads} matching the filters except the status filter, in one GROUP BY.

    Stage 12.3: the same numbers give the funnel and the total, and they are reused
    (app/database/query_cache.py) while the filters and the data are the same: turning a
    page, changing the sort order or picking a status in the funnel does not count the
    base again. Filters that depend on the clock are always counted anew."""
    def compute() -> dict[str, int]:
        return dict(db.execute(
            select(Business.crm_status, func.count(Business.id))
            .where(*conditions_for(filters, with_status=False))
            .group_by(Business.crm_status)).all())

    if depends_on_clock(filters):
        return compute()
    return dict(query_cache.cached(db, ("lead_status_counts", _counts_key(filters)), compute,
                                   tables=COUNT_TABLES))


def known_status_counts(db: Session, filters: LeadFilters) -> Optional[dict[str, int]]:
    """status_counts() if they are already kept for these filters and data, else None."""
    if depends_on_clock(filters):
        return None
    found = query_cache.peek(db, ("lead_status_counts", _counts_key(filters)),
                             tables=COUNT_TABLES)
    return dict(found) if found is not None else None


def _selected_statuses(filters: LeadFilters) -> Optional[set[str]]:
    if not filters.crm_status:
        return None
    statuses: set[str] = set()
    for value in filters.crm_status:
        statuses.update(CrmStatus.IN_WORK if value == IN_WORK else (value,))
    return statuses


def total_from(found: dict[str, int], filters: LeadFilters, *,
               skip_dnc: bool = False) -> int:
    """The number of leads matching all the filters, from status_counts()."""
    statuses = _selected_statuses(filters)
    return sum(count for status, count in found.items()
               if (statuses is None or status in statuses)
               and not (skip_dnc and status == CrmStatus.DO_NOT_CONTACT))


def count_leads(db: Session, filters: LeadFilters) -> int:
    return total_from(status_counts(db, filters), filters)


# Sorts the database can read in order from an index (updated_at, name_normalized and,
# for the score, lead_scores.score): a page is found by walking the index, not by
# sorting every matching lead.
INDEX_SORTS = ("updated", "name", "score")
SCAN_BUDGET = 10_000  # rows an in-order walk may look through for one page
DENSE_SHARE = 0.3  # without such an index: the share of leads above which one pass wins


def _in_order(sort: str, total: int, offset: int, limit: int, size: int) -> bool:
    """Should the page be read by walking the sort order (stage 12.3)?

    SQLite does not know how many leads a filter keeps, so for "status = NEW" (half of
    the base) it goes through the status index and sorts all of them, and with any filter
    it may look up every lead through the is_deleted index. We do know it: total (from
    the cached counts) out of size leads. When the matching leads are dense enough, the
    conditions are marked likely() and SQLite walks the sort index and stops after the
    page (100k leads: 30-190 ms -> under 1 ms); for rare matches it keeps its own plan
    (a few lookups and a small sort). The result is the same either way."""
    if size <= 0 or total <= 0:
        return False
    share = min(1.0, total / size)
    if sort in INDEX_SORTS:
        return share >= 0.5 or (offset + limit) / share <= SCAN_BUDGET
    return share >= DENSE_SHARE


def _page(db: Session, conditions: list, sort: str, direction: str, limit: int,
          offset: int, total: int) -> list[Business]:
    if sort == "score":
        # Scored leads first (NULLS LAST): while the page lies within them it is read
        # in the order of the lead_scores.score index; past them, the general query.
        score = LeadScore.score.desc() if direction == "desc" else LeadScore.score.asc()
        rows = list(db.scalars(
            select(Business).join(LeadScore, LeadScore.business_id == Business.id)
            .where(*conditions).order_by(score, Business.name_normalized, Business.id)
            .limit(limit).offset(offset)))
        if len(rows) == min(limit, total - offset):
            return rows
    statement = _order(select(Business).where(*conditions), sort, direction)
    return list(db.scalars(statement.limit(limit).offset(offset)))


def list_leads(db: Session, filters: LeadFilters, *, sort: str = "updated",
               direction: str = "desc", limit: int = 50, offset: int = 0) -> LeadList:
    ensure_filters_ready(db, filters, sort)
    if sort not in SORTS:
        raise ValidationAppError("Невідоме сортування")
    found = status_counts(db, filters)
    total = total_from(found, filters)
    businesses: list[Business] = []
    if total and offset < total:
        conditions = conditions_for(filters)
        size = db.scalar(select(func.max(Business.id))) or 0
        if _in_order(sort, total, offset, limit, size):
            conditions = [func.likely(condition) for condition in conditions]
        businesses = _page(db, conditions, sort, direction, limit, offset, total)
    status_counts_out = {status: found.get(status, 0) for status in CrmStatus.ALL}
    return LeadList(items=build_rows(db, businesses), total=total, limit=limit, offset=offset,
                    status_counts=status_counts_out)


def lead_ids(db: Session, filters: LeadFilters, *, sort: Optional[str] = None,
             direction: str = "asc", skip_dnc: bool = False) -> LeadIdsResponse:
    """IDs of the leads matching the filters (bulk actions: by id). With sort (stage 12.2,
    the lead queue) the IDs come in the list's own order, so the queue goes through the
    leads exactly as the person sees them; skip_dnc leaves «Не контактувати» out."""
    ensure_filters_ready(db, filters, sort or "")
    conditions = conditions_for(filters)
    if skip_dnc:
        conditions = [*conditions, Business.crm_status != CrmStatus.DO_NOT_CONTACT]
    statement = select(Business.id).where(*conditions)
    statement = _order(statement, sort, direction) if sort else statement.order_by(Business.id)
    ids = list(db.scalars(statement.limit(MAX_BATCH_BUSINESSES)))
    if len(ids) < MAX_BATCH_BUSINESSES:
        total = len(ids)  # all of them are here: nothing to count
    else:
        # Stage 12.3: the list has usually counted these filters already (the queue starts
        # from it); otherwise one plain COUNT, as before.
        found = known_status_counts(db, filters)
        total = (total_from(found, filters, skip_dnc=skip_dnc) if found is not None
                 else db.scalar(select(func.count(Business.id)).where(*conditions)) or 0)
    return LeadIdsResponse(ids=ids, total=total, truncated=total > len(ids))


def cities(db: Session) -> list[str]:
    return [name for name in db.scalars(
        select(Business.city_name).where(*live_conditions(), Business.city_name.is_not(None))
        .group_by(Business.city_name).order_by(Business.city_name)) if name]


# ---------- card ----------

def lead_detail(db: Session, business_id: int) -> LeadDetail:
    business = get_lead(db, business_id)
    row = build_rows(db, [business])[0]
    sources = [
        SourceOut(source=s.source, source_id=s.source_id, source_url=s.source_url,
                  fetched_at=as_utc(s.fetched_at))
        for s in db.scalars(select(BusinessSource).where(BusinessSource.business_id == business.id)
                            .order_by(BusinessSource.id))
    ]
    history = activity.business_activity(db, business.id, field="crm_status", limit=50)
    return LeadDetail(
        **row.model_dump(),
        region_name=business.region_name, lat=business.lat, lon=business.lon,
        sources=sources, contacts=list_contacts(db, business.id),
        website=business_rows(db, [business])[0],
        interactions=list_interactions(db, business.id),
        reminders=list_reminders(db, business.id),
        previous_status=history[0].old_value if history else None,
        status_changed_at=history[0].created_at if history else None,
        status_history=history,
        activity=activity.business_activity(db, business.id, limit=50),
        score_detail=scoring.score_detail(db, business.id),
    )


# ---------- status and priority ----------

def _set_value(db: Session, business_id: int, column, current: str, new: str) -> bool:
    """UPDATE businesses SET <column> = new WHERE id = .. AND <column> = current."""
    result = db.execute(
        update(Business).where(Business.id == business_id, column == current)
        .values({column.key: new, "updated_at": utcnow()})
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def _apply_status(db: Session, business_id: int, current: str, new: str, *,
                  actor: str = "user") -> Optional[bool]:
    """True = changed, False = changed meanwhile (not applied), None = nothing to do."""
    if current == new:
        return None
    if not _set_value(db, business_id, Business.crm_status, current, new):
        return False
    score_tracking.mark(db, business_id)  # a Core UPDATE: the ORM hooks do not see it
    activity.log(db, business_id, ActivityEntity.BUSINESS, "updated", entity_id=business_id,
                 field="crm_status", old=current, new=new, actor=actor)
    if new == CrmStatus.DO_NOT_CONTACT:
        close_open_reminders(db, business_id, actor=actor)
    # stage 11.4: "do not contact" and the stop statuses of a sequence stop it right away.
    sequence_engine.after_status_change(db, business_id, new, actor=actor)
    return True


def _apply_priority(db: Session, business_id: int, current: str, new: str, *,
                    actor: str = "user") -> Optional[bool]:
    if current == new:
        return None
    if not _set_value(db, business_id, Business.priority, current, new):
        return False
    activity.log(db, business_id, ActivityEntity.BUSINESS, "updated", entity_id=business_id,
                 field="priority", old=current, new=new, actor=actor)
    return True


def _conflict(what: str, label: str) -> ConflictError:
    return ConflictError(
        f"{what} уже змінено іншою дією: зараз «{label}». Онови картку й повтори",
        code="stale_value",
    )


def update_lead(db: Session, business_id: int, data: LeadUpdate) -> LeadDetail:
    business = get_lead(db, business_id)
    db.refresh(business)  # the latest committed values, not a cached copy
    sent = data.model_fields_set
    if data.expected_crm_status and data.expected_crm_status != business.crm_status:
        raise _conflict("Статус", CrmStatus.LABELS.get(business.crm_status, business.crm_status))
    if data.expected_priority and data.expected_priority != business.priority:
        raise _conflict("Пріоритет", Priority.LABELS.get(business.priority, business.priority))

    if data.crm_status is not None:
        if _apply_status(db, business.id, business.crm_status, data.crm_status) is False:
            db.rollback()
            raise _conflict("Статус", "інший")
    if data.priority is not None:
        if _apply_priority(db, business.id, business.priority, data.priority) is False:
            db.rollback()
            raise _conflict("Пріоритет", "інший")

    changes = {}
    if data.name is not None and data.name != business.name:
        if not normalize_name(data.name):
            raise ValidationAppError("Назва має містити літери або цифри")
        changes["name"] = data.name
    if "category_id" in sent and data.category_id != business.category_id:
        if data.category_id is not None and db.get(Category, data.category_id) is None:
            raise ValidationAppError("Категорію не знайдено")
        changes["category_id"] = data.category_id
    for name in ("city_name", "address"):
        if name in sent and getattr(data, name) != getattr(business, name):
            changes[name] = getattr(data, name)
    if changes:
        names = {}
        if "category_id" in changes:
            ids = [i for i in (business.category_id, changes["category_id"]) if i]
            names = dict(db.execute(select(Category.id, Category.name_uk)
                                    .where(Category.id.in_(ids))).all())
        for name, value in changes.items():
            old = getattr(business, name)
            if name == "category_id":
                old_text, new_text = names.get(old), names.get(value)
            else:
                old_text, new_text = old, value
            setattr(business, name, value)
            activity.log(db, business.id, ActivityEntity.BUSINESS, "updated",
                         entity_id=business.id, field=name, old=old_text, new=new_text)
        if "name" in changes:
            business.name_normalized = normalize_name(business.name)
        business.updated_at = utcnow()
    db.commit()
    db.expire(business)
    return lead_detail(db, business.id)


def _bulk(db: Session, ids: list[int], column, new: str, apply) -> BulkResult:
    result = BulkResult(requested=len(ids))
    found = 0
    for start in range(0, len(ids), CHUNK):
        chunk = ids[start:start + CHUNK]
        rows = db.execute(select(Business.id, Business.crm_status, column)
                          .where(Business.id.in_(chunk), *live_conditions())).all()
        found += len(rows)
        for business_id, status, current in rows:
            for _ in range(2):  # once more if the row changed between the read and the update
                if status == CrmStatus.DO_NOT_CONTACT:
                    result.skipped_dnc += 1
                    break
                outcome = apply(db, business_id, current, new)
                if outcome is None:
                    result.unchanged += 1
                    break
                if outcome:
                    result.updated += 1
                    break
                status, current = db.execute(select(Business.crm_status, column)
                                             .where(Business.id == business_id)).one()
    result.not_found = len(ids) - found
    db.commit()
    return result


def bulk_status(db: Session, ids: list[int], new: str) -> BulkResult:
    return _bulk(db, ids, Business.crm_status, new, _apply_status)


def bulk_priority(db: Session, ids: list[int], new: str) -> BulkResult:
    return _bulk(db, ids, Business.priority, new, _apply_priority)


def bulk_reminder(db: Session, ids: list[int], due_at, text: str, *,
                  tz_offset: Optional[int] = None) -> BulkReminderResult:
    """Stage 12.1: a lead that already has an open reminder with the same text on the same
    local day is skipped (skipped_duplicate): pressing the bulk action twice does not plan
    everything twice."""
    from app.services.crm.reminders import _check_due, open_same_day  # one-reminder rules

    due = _check_due(due_at)
    result = BulkReminderResult(requested=len(ids))
    found = 0
    for start in range(0, len(ids), CHUNK):
        chunk = ids[start:start + CHUNK]
        rows = db.execute(select(Business.id, Business.crm_status)
                          .where(Business.id.in_(chunk), *live_conditions())).all()
        found += len(rows)
        planned = open_same_day(db, [business_id for business_id, _ in rows], due, text,
                                tz_offset=tz_offset)
        for business_id, status in rows:
            if status == CrmStatus.DO_NOT_CONTACT:
                result.skipped_dnc += 1
                continue
            if business_id in planned:
                result.skipped_duplicate += 1
                continue
            reminder = Reminder(business_id=business_id, due_at=due, text=text, is_done=False)
            db.add(reminder)
            db.flush()
            activity.log(db, business_id, ActivityEntity.REMINDER, "created",
                         entity_id=reminder.id, new=text)
            db.execute(update(Business).where(Business.id == business_id)
                       .values(updated_at=utcnow()).execution_options(synchronize_session=False))
            result.updated += 1
    result.not_found = len(ids) - found
    db.commit()
    return result


# ---------- manual creation ----------

def similar_leads(db: Session, name_normalized: str, city: Optional[str],
                  phone: Optional[str]) -> list[Business]:
    conditions = []
    same_name = Business.name_normalized == name_normalized
    conditions.append(same_name & (Business.city_name == city) if city else same_name)
    if phone:
        conditions.append(Business.id.in_(select(Contact.business_id).where(
            Contact.type == ContactType.PHONE, Contact.value_normalized == phone,
            Contact.deleted_at.is_(None))))
    return list(db.scalars(select(Business).where(*live_conditions(), or_(*conditions))
                           .order_by(Business.id).limit(5)))


def create_lead(db: Session, data: LeadCreate) -> LeadDetail:
    name_normalized = normalize_name(data.name)
    if not name_normalized:
        raise ValidationAppError("Назва має містити літери або цифри")
    if data.category_id is not None and db.get(Category, data.category_id) is None:
        raise ValidationAppError("Категорію не знайдено")
    phone = normalize_contact(ContactType.PHONE, data.phone) if data.phone else None
    email = normalize_contact(ContactType.EMAIL, data.email) if data.email else None
    if not data.force:
        similar = similar_leads(db, name_normalized, data.city_name, phone)
        if similar:
            raise ConflictError(
                "Схожий бізнес уже є в базі. Відкрий його або створи новий запис усе одно",
                code="possible_duplicate",
                details={"duplicates": [
                    {"id": b.id, "name": b.name, "city_name": b.city_name} for b in similar
                ]},
            )
    now = utcnow()
    business = Business(
        name=data.name, name_normalized=name_normalized, category_id=data.category_id,
        city_name=data.city_name, region_name=data.region_name, address=data.address,
        website_url=data.website_url, crm_status=data.crm_status, priority=data.priority,
        is_deleted=False,
    )
    db.add(business)
    db.flush()
    db.add(BusinessSource(business_id=business.id, source=ContactSource.MANUAL,
                          source_id=f"manual-{business.id}", fetched_at=now))
    found = []
    if phone:
        found.append(FoundContact(type=ContactType.PHONE, raw=data.phone, normalized=phone,
                                  source=ContactSource.MANUAL, obtained_at=now,
                                  method=ContactMethod.TAG))
    if email:
        found.append(FoundContact(type=ContactType.EMAIL, raw=data.email, normalized=email,
                                  source=ContactSource.MANUAL, obtained_at=now,
                                  method=ContactMethod.TAG))
    if found:
        add_contacts(db, business.id, found)
    activity.log(db, business.id, ActivityEntity.BUSINESS, "created", entity_id=business.id,
                 new=business.name)
    if data.note:
        db.add(Interaction(business_id=business.id, kind="NOTE", text=data.note, occurred_at=now))
    db.commit()
    return lead_detail(db, business.id)

