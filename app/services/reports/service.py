"""Report numbers computed from the database with aggregated (GROUP BY) queries.

Definitions shared with the dashboard and the lead list (stage 7):
- a lead is a live business: not deleted, not merged into another one;
- filters are the lead list's filters (app.services.crm.leads.conditions_for);
- CRM status and website status are independent dimensions and never mixed;
- the website status is the business's current status (businesses.website_status).
  A later automatic check never replaces it here, and manual decisions are counted
  separately (the check that set the current status was MANUAL);
- deleted contacts are never counted.

Period: "leads" sections count the leads added to the base in the period (creation
date); the activity section counts events dated in the period (interaction date,
reminder completion, status change) of the leads matching the other filters. Open and
overdue reminders describe the current moment.
"""
from dataclasses import replace
from datetime import date, datetime
from typing import Optional

from sqlalchemy import and_, case, exists, func, inspect, select, true
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import ActivityLog, Business, Category, Contact, Interaction, Reminder
from app.models.business import ContactType
from app.models.crm import ActivityEntity, CrmStatus, InteractionKind, Priority
from app.models.mixins import utcnow
from app.models.verification import CheckTrigger, WebsiteCheck, WebsiteStatus
from app.schemas.reports import (
    Activity,
    AppliedFilter,
    Categories,
    CategoryItem,
    CityItem,
    CityOption,
    ContactsReport,
    Funnel,
    Geography,
    NamedCount,
    Overview,
    PeriodOption,
    PeriodOut,
    RegionItem,
    ReportOptions,
    ReportOut,
    ShareItem,
    Timeline,
    TimelinePoint,
    WebsiteItem,
    Websites,
)
from app.services.crm.activity import CONTACT_LABELS
from app.services.crm.common import live_conditions
from app.services.crm.leads import SOCIAL_TYPES, LeadFilters, conditions_for
from app.services.crm.stats import count_by, funnel_numbers, reminder_counts
from app.services.reports.describe import describe_filters
from app.services.reports.period import (
    LABELS as PERIOD_LABELS,
)
from app.services.reports.period import (
    PERIODS,
    Period,
    bucket_for,
    bucket_label,
    bucket_start,
    next_bucket,
    to_local,
)

CITY_LIMIT = 20
CITY_CATEGORY_CITIES = 10
CITY_CATEGORY_TOP = 3
MAX_TIMELINE_POINTS = 400
REQUIRED = {
    "businesses": {"crm_status", "priority", "region_name", "website_status"},
    "contacts": {"deleted_at"},
    "interactions": set(),
    "reminders": set(),
    "activity_log": set(),
    "website_checks": set(),
}

# The website section: (key, label, website_status, manual decision?)
WEBSITE_ROWS = (
    ("found_manual", "Сайт є (підтверджено вручну)", WebsiteStatus.WEBSITE_FOUND, True),
    ("found_auto", "Сайт знайдено автоматично", WebsiteStatus.WEBSITE_FOUND, False),
    ("no_website_manual", "Сайту немає (підтверджено вручну)",
     WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, True),
    ("not_found", "Сайт не знайдено (автоматично)", WebsiteStatus.WEBSITE_NOT_FOUND, False),
    ("uncertain", "Невизначено", WebsiteStatus.UNCERTAIN, False),
    ("broken", "Сайт не працює", WebsiteStatus.WEBSITE_BROKEN, False),
    ("unchecked", "Ще не перевірялися", None, False),
)


class SchemaOutdatedError(AppError):
    status_code = 503
    code = "schema_outdated"


def ensure_schema(db: Session) -> None:
    """Reports need the CRM tables (migration 0005): a clear error instead of a 500."""
    inspector = inspect(db.get_bind())
    for table, columns in REQUIRED.items():
        if not inspector.has_table(table):
            break
        if columns - {column["name"] for column in inspector.get_columns(table)}:
            break
    else:
        return
    raise SchemaOutdatedError(
        "База даних не оновлена до поточної версії. Виконай: "
        ".\\.venv\\Scripts\\python.exe -m alembic upgrade head"
    )


def share(count: int, total: int) -> Optional[float]:
    return round(count / total, 4) if total else None


def _sum(condition):
    return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)


def _within(period: Period, column):
    conditions = period.contains(column)
    return and_(true(), *conditions) if conditions else true()


def _local_date(column, tz_offset: int):
    """SQLite date() of a stored UTC moment in the user's local time zone."""
    return func.date(column, f"{-tz_offset:+d} minutes")


def _parse_date(value) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


# ---------- sections ----------

def _status_items(by_status: dict, total: int) -> list[ShareItem]:
    return [ShareItem(key=s, label=CrmStatus.LABELS[s], count=by_status.get(s, 0),
                      share=share(by_status.get(s, 0), total)) for s in CrmStatus.ALL]


def _websites(db: Session, base: list, total: int) -> Websites:
    # Trigger of the latest finished check that produced the current status.
    decided_by = (
        select(WebsiteCheck.triggered_by)
        .where(WebsiteCheck.business_id == Business.id,
               WebsiteCheck.status == Business.website_status)
        .order_by(WebsiteCheck.finished_at.desc(), WebsiteCheck.id.desc())
        .limit(1).correlate(Business).scalar_subquery()
    )
    manual = case((decided_by == CheckTrigger.MANUAL, 1), else_=0)
    found: dict[tuple, int] = {}
    for status, is_manual, count in db.execute(
            select(Business.website_status, manual, func.count(Business.id))
            .where(*base).group_by(Business.website_status, manual)):
        if status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE:
            is_manual = 1  # a person's decision by definition
        key = (status, bool(is_manual))
        found[key] = found.get(key, 0) + count
    items = []
    for key, label, status, is_manual in WEBSITE_ROWS:
        count = found.get((status, is_manual), 0)
        items.append(WebsiteItem(key=key, label=label, status=status, manual=is_manual,
                                 count=count, share=share(count, total)))
    by_key = {item.key: item.count for item in items}
    return Websites(
        total=total, items=items,
        website_found=by_key["found_manual"] + by_key["found_auto"],
        manual_decisions=by_key["found_manual"] + by_key["no_website_manual"],
        checked=total - by_key["unchecked"], unchecked=by_key["unchecked"],
    )


def _contacts(db: Session, base: list, total: int) -> ContactsReport:
    per_business = (
        select(
            Contact.business_id.label("business_id"),
            func.max(case((Contact.type == ContactType.PHONE, 1), else_=0)).label("phone"),
            func.max(case((Contact.type == ContactType.EMAIL, 1), else_=0)).label("email"),
            func.max(case((Contact.type.in_(SOCIAL_TYPES), 1), else_=0)).label("social"),
            func.count(Contact.id).label("n"),
        ).where(Contact.deleted_at.is_(None)).group_by(Contact.business_id).subquery()
    )
    row = db.execute(
        select(
            func.coalesce(func.sum(per_business.c.phone), 0),
            func.coalesce(func.sum(per_business.c.email), 0),
            func.coalesce(func.sum(per_business.c.social), 0),
            _sum(per_business.c.n >= 2),
            _sum(per_business.c.n >= 1),
            func.coalesce(func.sum(per_business.c.n), 0),
        ).select_from(Business)
        .outerjoin(per_business, per_business.c.business_id == Business.id).where(*base)
    ).one()
    by_type = dict(db.execute(
        select(Contact.type, func.count(Contact.id))
        .join(Business, Business.id == Contact.business_id)
        .where(*base, Contact.deleted_at.is_(None)).group_by(Contact.type)).all())
    contacts_total = int(row[5])
    with_any = int(row[4])
    return ContactsReport(
        total=total, with_phone=int(row[0]), with_email=int(row[1]), with_social=int(row[2]),
        with_multiple=int(row[3]), with_any=with_any, without=total - with_any,
        contacts_total=contacts_total,
        by_type=[ShareItem(key=kind, label=CONTACT_LABELS.get(kind, kind),
                           count=by_type.get(kind, 0),
                           share=share(by_type.get(kind, 0), contacts_total))
                 for kind in ContactType.MAIN_ORDER],
    )


def _category_names(db: Session) -> dict[int, tuple[str, int]]:
    return {row.id: (row.name_uk, row.sort_order)
            for row in db.execute(select(Category.id, Category.name_uk, Category.sort_order))}


def _geography(db: Session, base: list, total: int, names: dict, *,
               city_limit: Optional[int]) -> Geography:
    pairs: dict[tuple, int] = {}
    regions: dict[Optional[str], list[int]] = {}  # region -> [leads, known cities]
    unknown_city = 0
    for city, region, count in db.execute(
            select(Business.city_name, Business.region_name, func.count(Business.id))
            .where(*base).group_by(Business.city_name, Business.region_name)):
        city = (city or "").strip() or None
        region = (region or "").strip() or None
        entry = regions.setdefault(region, [0, 0])
        entry[0] += count
        if city is None:
            unknown_city += count
            continue
        if (city, region) not in pairs:
            entry[1] += 1
        pairs[(city, region)] = pairs.get((city, region), 0) + count
    ordered = sorted(pairs.items(), key=lambda item: (-item[1], item[0][0].lower(),
                                                      (item[0][1] or "").lower()))
    shown = ordered if city_limit is None else ordered[:city_limit]

    # Top categories inside the largest cities (every city in a full export).
    detailed = {key for key, _ in (shown if city_limit is None
                                   else ordered[:CITY_CATEGORY_CITIES])}
    per_city: dict[tuple, list[tuple[str, int]]] = {}
    if detailed:
        for city, region, category_id, count in db.execute(
                select(Business.city_name, Business.region_name, Business.category_id,
                       func.count(Business.id))
                .where(*base, Business.city_name.is_not(None))
                .group_by(Business.city_name, Business.region_name, Business.category_id)):
            key = ((city or "").strip() or None, (region or "").strip() or None)
            if key in detailed:
                per_city.setdefault(key, []).append((_category_name(names, category_id), count))
    cities = []
    for (city, region), count in shown:
        top = sorted(per_city.get((city, region), []), key=lambda item: (-item[1], item[0]))
        cities.append(CityItem(
            name=city, region=region, count=count, share=share(count, total),
            top_categories=[NamedCount(name=n, count=c) for n, c in top[:CITY_CATEGORY_TOP]],
        ))
    region_items = [
        RegionItem(name=region, count=values[0], share=share(values[0], total), cities=values[1])
        for region, values in sorted(regions.items(),
                                     key=lambda item: (item[0] is None, -item[1][0],
                                                       (item[0] or "").lower()))
    ]
    return Geography(
        total=total, cities=cities, cities_total=len(ordered),
        other_cities_leads=sum(count for _, count in ordered[len(shown):]),
        unknown_city=unknown_city, regions=region_items,
        unknown_region=regions.get(None, [0, 0])[0],
    )


def _category_name(names: dict, category_id: Optional[int]) -> str:
    if not category_id:
        return "Без категорії"
    return names.get(category_id, (f"Категорія #{category_id}", 0))[0]


def _categories(db: Session, base: list, total: int, names: dict) -> Categories:
    counts: dict[Optional[int], dict[str, int]] = {}
    for category_id, status, count in db.execute(
            select(Business.category_id, Business.crm_status, func.count(Business.id))
            .where(*base).group_by(Business.category_id, Business.crm_status)):
        statuses = counts.setdefault(category_id, {})
        statuses[status] = statuses.get(status, 0) + count
    items = []
    for category_id, statuses in counts.items():
        name = _category_name(names, category_id)
        count = sum(statuses.values())
        items.append(CategoryItem(
            id=category_id, name=name, count=count, share=share(count, total),
            statuses={s: statuses.get(s, 0) for s in CrmStatus.ALL},
        ))
    items.sort(key=lambda item: (item.id is None, -item.count, item.name.lower()))
    used = {item.id for item in items if item.id is not None}
    return Categories(total=total, items=items,
                      empty_categories=len([cid for cid in names if cid not in used]))


def _activity(db: Session, scope: list, period: Period, *, tz_offset: int,
              now: datetime) -> Activity:
    by_kind = dict(db.execute(
        select(Interaction.kind, func.count(Interaction.id))
        .join(Business, Business.id == Interaction.business_id)
        .where(*scope, *period.contains(Interaction.occurred_at))
        .group_by(Interaction.kind)).all())
    interactions_total = sum(by_kind.values())

    closed_dnc = exists().where(ActivityLog.entity_type == ActivityEntity.REMINDER,
                                ActivityLog.action == "closed_dnc",
                                ActivityLog.entity_id == Reminder.id)
    done_in_period = Reminder.is_done.is_(True) & _within(period, Reminder.done_at)
    row = db.execute(
        select(
            _sum(_within(period, Reminder.created_at)),
            _sum(done_in_period & ~closed_dnc),
            _sum(done_in_period & closed_dnc),
        ).join(Business, Business.id == Reminder.business_id).where(*scope)
    ).one()
    open_now = reminder_counts(db, scope, tz_offset=tz_offset, now=now)

    changes = dict(db.execute(
        select(ActivityLog.new_value, func.count(ActivityLog.id))
        .join(Business, Business.id == ActivityLog.business_id)
        .where(*scope, ActivityLog.entity_type == ActivityEntity.BUSINESS,
               ActivityLog.field == "crm_status", *period.contains(ActivityLog.created_at))
        .group_by(ActivityLog.new_value)).all())
    changes_total = sum(changes.values())
    return Activity(
        interactions_total=interactions_total,
        by_kind=[ShareItem(key=k, label=InteractionKind.LABELS[k], count=by_kind.get(k, 0),
                           share=share(by_kind.get(k, 0), interactions_total))
                 for k in InteractionKind.ALL],
        calls=by_kind.get(InteractionKind.CALL, 0),
        messages=by_kind.get(InteractionKind.MESSAGE, 0),
        meetings=by_kind.get(InteractionKind.MEETING, 0),
        notes=by_kind.get(InteractionKind.NOTE, 0),
        reminders_created=int(row[0]), reminders_done=int(row[1]),
        reminders_closed_dnc=int(row[2]),
        reminders_active=open_now["open"], reminders_overdue=open_now["overdue"],
        status_changes=changes_total,
        status_changes_to=[ShareItem(key=s, label=CrmStatus.LABELS[s], count=changes.get(s, 0),
                                     share=share(changes.get(s, 0), changes_total))
                           for s in CrmStatus.ALL],
    )


def _daily(db: Session, statement) -> dict[date, int]:
    result: dict[date, int] = {}
    for day, count in db.execute(statement):
        parsed = _parse_date(day)
        if parsed is not None:
            result[parsed] = result.get(parsed, 0) + count
    return result


def _timeline(db: Session, base: list, scope: list, period: Period, *,
              now: datetime) -> Timeline:
    offset = period.tz_offset
    leads_day = _local_date(Business.created_at, offset)
    leads = _daily(db, select(leads_day, func.count(Business.id)).where(*base)
                   .group_by(leads_day))
    interaction_day = _local_date(Interaction.occurred_at, offset)
    interactions = _daily(db, select(interaction_day, func.count(Interaction.id))
                          .join(Business, Business.id == Interaction.business_id)
                          .where(*scope, *period.contains(Interaction.occurred_at))
                          .group_by(interaction_day))
    change_day = _local_date(ActivityLog.created_at, offset)
    changes = _daily(db, select(change_day, func.count(ActivityLog.id))
                     .join(Business, Business.id == ActivityLog.business_id)
                     .where(*scope, ActivityLog.entity_type == ActivityEntity.BUSINESS,
                            ActivityLog.field == "crm_status",
                            *period.contains(ActivityLog.created_at))
                     .group_by(change_day))
    known = set(leads) | set(interactions) | set(changes)
    today = to_local(now, offset).date()
    first = period.date_from or (min(known) if known else None)
    last = period.date_to or (max([today, *known]) if known or period.date_from else None)
    if first is None or last is None or first > last:
        return Timeline(bucket=None, points=[])
    bucket = bucket_for(first, last)
    totals: dict[date, list[int]] = {}
    for index, series in enumerate((leads, interactions, changes)):
        for day, count in series.items():
            if first <= day <= last:
                totals.setdefault(bucket_start(day, bucket), [0, 0, 0])[index] += count
    points = []
    cursor = bucket_start(first, bucket)
    while cursor <= last and len(points) < MAX_TIMELINE_POINTS:
        values = totals.get(cursor, [0, 0, 0])
        points.append(TimelinePoint(start=cursor, label=bucket_label(cursor, bucket),
                                    leads_created=values[0], interactions=values[1],
                                    status_changes=values[2]))
        cursor = next_bucket(cursor, bucket)
    return Timeline(bucket=bucket, points=points)


def _notes(period: Period) -> list[str]:
    notes = [
        "Ліди — бізнеси в базі без об'єднаних дублікатів і видалених записів. "
        "Видалені контакти не враховуються.",
        "CRM-статус (робота з клієнтом) і статус сайту («Перевірка сайтів») — окремі "
        "показники. Статус сайту — чинний статус бізнесу: результат пізнішої автоматичної "
        "перевірки його не підміняє, ручні рішення рахуються окремо.",
        "«Невизначено» — статус UNCERTAIN; на Dashboard це «Потребують перевірки».",
        f"Межі днів — за часовим поясом {period.zone_label}.",
        "Автор взаємодій не зберігається (застосунок для одного користувача).",
        "Демо-сайти (Demo Studio) у звітах не враховуються: їх список — на сторінці Demo Studio.",
    ]
    if not period.is_all:
        notes.insert(0, "За період: ліди, додані в базу у вибраний період (дата створення "
                        "запису); активність CRM — події з датою в цьому періоді для лідів, "
                        "що відповідають іншим фільтрам. Активні й прострочені нагадування — "
                        "на поточний момент.")
    return notes


# ---------- the report ----------

def build_report(db: Session, filters: LeadFilters, period: Period, *,
                 city_limit: Optional[int] = CITY_LIMIT,
                 now: Optional[datetime] = None) -> ReportOut:
    ensure_schema(db)
    now = now or utcnow()
    filters = replace(filters, created_from=None, created_to=None,
                      tz_offset=period.tz_offset)
    scope = conditions_for(filters)
    base = conditions_for(replace(filters, created_from=period.start,
                                  created_to=period.end))

    by_status = count_by(db, Business.crm_status, base)
    by_priority = count_by(db, Business.priority, base)
    funnel = funnel_numbers(by_status)
    total = funnel["total"]
    websites = _websites(db, base, total)
    contacts = _contacts(db, base, total)
    names = _category_names(db)
    by_website = {item.key: item.count for item in websites.items}

    overview = Overview(
        **funnel,
        with_contacts=contacts.with_any, without_contacts=contacts.without,
        confirmed_no_website=by_website["no_website_manual"],
        website_found=websites.website_found, uncertain=by_website["uncertain"],
    )
    applied = [AppliedFilter(label="Період", value=period.label)]
    applied += [AppliedFilter(label=label, value=value)
                for label, value in describe_filters(db, filters)]
    return ReportOut(
        generated_at=now,
        period=PeriodOut(key=period.key, label=period.label, start=period.start,
                         end=period.end, date_from=period.date_from, date_to=period.date_to,
                         tz_offset=period.tz_offset, zone=period.zone_label),
        filters=applied,
        overview=overview,
        funnel=Funnel(
            total=total, statuses=_status_items(by_status, total),
            priorities=[ShareItem(key=p, label=Priority.LABELS[p],
                                  count=by_priority.get(p, 0),
                                  share=share(by_priority.get(p, 0), total))
                        for p in reversed(Priority.ALL)],
            in_work=funnel["in_work"], clients=funnel["clients"], rejected=funnel["rejected"],
        ),
        geography=_geography(db, base, total, names, city_limit=city_limit),
        categories=_categories(db, base, total, names),
        websites=websites,
        contacts=contacts,
        activity=_activity(db, scope, period, tz_offset=period.tz_offset, now=now),
        timeline=_timeline(db, base, scope, period, now=now),
        notes=_notes(period),
    )


def report_options(db: Session) -> ReportOptions:
    """Regions and cities of the whole base (for the filter form)."""
    ensure_schema(db)
    live = live_conditions()
    regions = [NamedCount(name=name, count=count) for name, count in db.execute(
        select(Business.region_name, func.count(Business.id))
        .where(*live, Business.region_name.is_not(None), Business.region_name != "")
        .group_by(Business.region_name).order_by(Business.region_name))]
    cities = [CityOption(name=name, region=region or None, count=count)
              for name, region, count in db.execute(
                  select(Business.city_name, Business.region_name, func.count(Business.id))
                  .where(*live, Business.city_name.is_not(None), Business.city_name != "")
                  .group_by(Business.city_name, Business.region_name)
                  .order_by(Business.city_name, Business.region_name))]
    return ReportOptions(
        regions=regions, cities=cities,
        periods=[PeriodOption(key=key, label=PERIOD_LABELS[key]) for key in PERIODS],
    )
