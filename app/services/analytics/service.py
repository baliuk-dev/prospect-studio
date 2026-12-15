"""Numbers of the analytics page: one request = a handful of aggregate queries.

Funnel: the leads FOUND in the period (created_at, plus the lead filters) and how far each
of them got by now. Every step is counted on its own (a lead may have a demo without a
recorded contact), so a step can be larger than the previous one; the conversion is shown
as it is. Channels and outcomes: interactions that HAPPENED in the period. Forecast: the
open deals now, by the expected close month, and the deals closed in the period. Goals: the
current local month for the whole base (the filters do not apply to the goals).
"""
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import case, distinct, exists, func, or_, select, union
from sqlalchemy.orm import Session

from app.core.errors import ValidationAppError
from app.database.readiness import STAGE_11_6
from app.models import ActivityLog, Business, DemoSite
from app.models.communications import Channel, Direction, Outcome
from app.models.crm import INTERACTIONS, CrmStatus, InteractionKind
from app.models.mixins import utcnow
from app.models.publishing import DemoFeedback, DemoPublication, FeedbackStatus
from app.models.sales import Deal, DealStage, Proposal
from app.models.verification import WebsiteStatus
from app.schemas.analytics import (
    AnalyticsOut,
    ChannelRow,
    Forecast,
    ForecastMonth,
    FunnelStep,
    GoalProgress,
    GoalsOut,
    Money,
    OutcomeRow,
    WonMonth,
)
from app.schemas.reports import AppliedFilter, PeriodOut
from app.services import schema_guard
from app.services.analytics import months
from app.services.analytics.goals import get_goals
from app.services.crm.common import live_conditions
from app.services.crm.leads import LeadFilters, conditions_for
from app.services.reports.describe import describe_filters
from app.services.reports.period import Period, to_local
from app.services.sales import money
from app.services.sales.deals import weighted as weighted_amount
from app.services.sales.settings import get_sales_settings
from app.workers.timeutil import as_utc

VERSION = "1.6.0"
WHAT = "публічні демо й відгуки (аналітика рахує їх у воронці)"
FORECAST_MONTHS = 6
WON_MONTHS = 6

I = INTERACTIONS.c  # noqa: E741 - the interactions table, as in app/services/comms
CONTACT_KINDS = tuple(kind for kind in InteractionKind.ALL if kind != InteractionKind.NOTE)
CONTACTED_STATUSES = (CrmStatus.CONTACTED, CrmStatus.INTERESTED, CrmStatus.NEGOTIATION,
                      CrmStatus.CLIENT)
REPLIED_STATUSES = (CrmStatus.INTERESTED, CrmStatus.NEGOTIATION, CrmStatus.CLIENT)
REPLY_OUTCOMES = (Outcome.REPLIED, Outcome.INTERESTED, Outcome.NOT_INTERESTED, Outcome.MEETING)
POSITIVE_OUTCOMES = (Outcome.INTERESTED, Outcome.MEETING)
NO_WEBSITE = (WebsiteStatus.WEBSITE_NOT_FOUND, WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE)
NONE_KEY = "NONE"


def ready(db: Session) -> bool:
    return schema_guard.is_ready(db, STAGE_11_6)


def ensure_ready(db: Session) -> None:
    schema_guard.ensure(db, STAGE_11_6, VERSION, WHAT)


def share(count: int, total: int) -> Optional[float]:
    return round(count / total, 4) if total else None


# ---------- funnel ----------

def _interaction(*conditions):
    return exists().where(I.business_id == Business.id, *conditions)


def _reply_condition():
    return or_(I.kind == InteractionKind.CLIENT_REPLY, I.direction == Direction.INBOUND,
               I.outcome.in_(REPLY_OUTCOMES))


STEPS = (
    ("found", "Знайдено", "Ліди, додані за період (з урахуванням фільтрів)"),
    ("checked", "Сайт перевірено", "Є результат перевірки сайту — автоматичний чи ручний"),
    ("no_website", "Без сайту", "Сайт не знайдено або підтверджено вручну, що його немає"),
    ("contacted", "Контакт", "Є дзвінок, повідомлення чи зустріч (не нотатка) або статус "
                             "«Контакт» і далі"),
    ("replied", "Відповіли", "Вхідна відповідь, результат «Відповіли / Зацікавлені / "
                             "Не цікаво / Зустріч» або статус «Зацікавлені» і далі"),
    ("demo", "Демо створено", "Для ліда є демо-сайт у Demo Studio"),
    ("demo_viewed", "Демо переглянуто", "Публічну сторінку демо відкривали або клієнт "
                                        "залишив відгук"),
    ("proposal_sent", "КП надіслано", "Комерційна пропозиція позначена надісланою"),
    ("client", "Клієнт", "Статус «Клієнт» або виграна угода"),
)


def _step_conditions() -> dict:
    return {
        "checked": or_(Business.website_status.is_not(None),
                       Business.website_checked_at.is_not(None)),
        "no_website": Business.website_status.in_(NO_WEBSITE),
        "contacted": or_(Business.crm_status.in_(CONTACTED_STATUSES),
                         _interaction(I.kind.in_(CONTACT_KINDS))),
        "replied": or_(Business.crm_status.in_(REPLIED_STATUSES),
                       _interaction(_reply_condition())),
        "demo": exists().where(DemoSite.business_id == Business.id),
        "demo_viewed": or_(
            exists().where(DemoPublication.business_id == Business.id,
                           DemoPublication.views_count > 0),
            exists().where(DemoFeedback.business_id == Business.id,
                           DemoFeedback.status != FeedbackStatus.SPAM)),
        "proposal_sent": exists().where(Proposal.business_id == Business.id,
                                        Proposal.sent_at.is_not(None)),
        "client": or_(Business.crm_status == CrmStatus.CLIENT,
                      exists().where(Deal.business_id == Business.id,
                                     Deal.stage == DealStage.WON)),
    }


def funnel(db: Session, base: list) -> list[FunnelStep]:
    conditions = _step_conditions()
    columns = [func.count(Business.id)] + [
        func.coalesce(func.sum(case((conditions[key], 1), else_=0)), 0)
        for key, _, _ in STEPS[1:]]
    values = [int(value or 0) for value in db.execute(select(*columns).where(*base)).one()]
    total = values[0]
    steps: list[FunnelStep] = []
    for index, (key, label, hint) in enumerate(STEPS):
        count = values[index]
        previous = values[index - 1] if index else None
        steps.append(FunnelStep(key=key, label=label, hint=hint, count=count,
                                share=share(count, total),
                                conversion=share(count, previous) if index else None))
    return steps


# ---------- channels ----------

def channels(db: Session, scope: list, period: Period) -> tuple[list[ChannelRow], list[OutcomeRow]]:
    where = [*scope, I.kind.in_(CONTACT_KINDS), *period.contains(I.occurred_at)]
    source = INTERACTIONS.join(Business, Business.id == I.business_id)
    replied = _reply_condition()
    rows = db.execute(
        select(I.channel, func.count(),
               func.coalesce(func.sum(case((I.direction == Direction.OUTBOUND, 1), else_=0)), 0),
               func.coalesce(func.sum(case((I.direction == Direction.INBOUND, 1), else_=0)), 0),
               func.count(distinct(I.business_id)),
               func.count(distinct(case((replied, I.business_id)))),
               func.coalesce(func.sum(case((I.outcome.in_(POSITIVE_OUTCOMES), 1), else_=0)), 0))
        .select_from(source).where(*where).group_by(I.channel)).all()
    by_key = {(row[0] or NONE_KEY): row for row in rows}
    order = [*Channel.ALL, NONE_KEY]
    known = [key for key in order if key in by_key]
    known += sorted(key for key in by_key if key not in order)  # an unknown stored value
    out = []
    for key in known:
        _, total, outbound, inbound, leads, replied_leads, positive = by_key[key]
        out.append(ChannelRow(
            key=key, label=Channel.LABELS.get(key, "Канал не вказано" if key == NONE_KEY else key),
            interactions=int(total), outbound=int(outbound or 0), inbound=int(inbound or 0),
            leads=int(leads), replied_leads=int(replied_leads), positive=int(positive or 0),
            response_rate=share(int(replied_leads), int(leads))))
    outcome_rows = dict(db.execute(select(I.outcome, func.count()).select_from(source)
                                   .where(*where).group_by(I.outcome)).all())
    outcomes = [OutcomeRow(key=key, label=Outcome.LABELS[key], count=int(outcome_rows[key]))
                for key in Outcome.ALL if outcome_rows.get(key)]
    if outcome_rows.get(None):
        outcomes.append(OutcomeRow(key=NONE_KEY, label="Результат не вказано",
                                   count=int(outcome_rows[None])))
    return out, outcomes


# ---------- money ----------

class Amount:
    """A sum in the target currency; amounts without an exchange rate stay apart."""

    def __init__(self, currency: str, rates: dict, missing: set):
        self.currency, self.rates, self.missing = currency, rates, missing
        self.minor = 0
        self.converted = 0
        self.other: dict[str, int] = {}

    def add(self, minor: int, currency: str) -> None:
        try:
            self.minor += money.convert(minor, currency, self.currency, self.rates)
            self.converted += 1
        except ValidationAppError:
            self.other[currency] = self.other.get(currency, 0) + minor
            for code in (currency, self.currency):
                if code != "UAH" and not _has_rate(self.rates, code):
                    self.missing.add(code)

    def out(self) -> Money:
        return Money(currency=self.currency, amount_minor=self.minor,
                     other=dict(sorted(self.other.items())))


def _has_rate(rates: dict, code: str) -> bool:
    try:
        return money.convert(100, code, "UAH", rates) > 0
    except ValidationAppError:
        return False


# ---------- forecast ----------

def forecast(db: Session, scope: list, period: Period, *, now: datetime) -> Forecast:
    settings = get_sales_settings(db)
    currency, rates = settings.default_currency, settings.rates
    missing: set[str] = set()
    new = lambda: Amount(currency, rates, missing)  # noqa: E731 - a short factory
    tz = period.tz_offset
    today = to_local(now, tz).date()
    current = months.first_day(today)
    source = select(Deal).join(Business, Business.id == Deal.business_id)

    buckets: dict[str, list] = {}
    order = ["overdue", *(months.key(months.shift(current, step))
                          for step in range(FORECAST_MONTHS)), "later", "none"]
    labels = {"overdue": "Прострочено (дата минула)", "later": "Пізніше", "none": "Без дати"}
    for step in range(FORECAST_MONTHS):
        month = months.shift(current, step)
        labels[months.key(month)] = months.label(month)
    open_amount, open_weighted, open_count = new(), new(), 0
    limit = months.shift(current, FORECAST_MONTHS)
    for deal in db.scalars(source.where(*scope, Deal.stage.in_(DealStage.OPEN))):
        expected: Optional[date] = deal.expected_close_on
        if expected is None:
            key = "none"
        elif expected < today:
            key = "overdue"
        elif expected >= limit:
            key = "later"
        else:
            key = months.key(expected)
        bucket = buckets.setdefault(key, [0, new(), new()])
        bucket[0] += 1
        bucket[1].add(deal.amount_minor, deal.currency)
        bucket[2].add(weighted_amount(deal), deal.currency)
        open_count += 1
        open_amount.add(deal.amount_minor, deal.currency)
        open_weighted.add(weighted_amount(deal), deal.currency)
    forecast_months = []
    for key in order:
        count, amount, weighted = buckets.get(key, (0, new(), new()))
        if count or key not in ("overdue", "later", "none"):
            forecast_months.append(ForecastMonth(key=key, label=labels[key], deals=count,
                                                 amount=amount.out(), weighted=weighted.out()))

    first = months.shift(current, -(WON_MONTHS - 1))
    start, _ = months.bounds(first, tz)
    won_by_month: dict[str, list] = {}
    for deal in db.scalars(source.where(*scope, Deal.stage == DealStage.WON,
                                        Deal.closed_at.is_not(None), Deal.closed_at >= start)):
        key = months.key(months.local_month(as_utc(deal.closed_at), tz))
        bucket = won_by_month.setdefault(key, [0, new()])
        bucket[0] += 1
        bucket[1].add(deal.amount_minor, deal.currency)
    won_months = []
    for step in range(WON_MONTHS):
        month = months.shift(first, step)
        count, amount = won_by_month.get(months.key(month), (0, new()))
        won_months.append(WonMonth(key=months.key(month), label=months.label(month),
                                   deals=count, amount=amount.out()))

    won, lost, won_amount, cycle = 0, 0, new(), []
    closed = source.where(*scope, Deal.stage.in_(DealStage.CLOSED), Deal.closed_at.is_not(None),
                          *period.contains(Deal.closed_at))
    for deal in db.scalars(closed):
        if deal.stage == DealStage.LOST:
            lost += 1
            continue
        won += 1
        won_amount.add(deal.amount_minor, deal.currency)
        days = (as_utc(deal.closed_at) - as_utc(deal.created_at)) / timedelta(days=1)
        cycle.append(max(0.0, days))
    average = None
    if won_amount.converted:
        average = Money(currency=currency,
                        amount_minor=money.round_half_up(Decimal(won_amount.minor)
                                                         / won_amount.converted))
    return Forecast(
        currency=currency, missing_rates=sorted(missing), open_deals=open_count,
        open_amount=open_amount.out(), open_weighted=open_weighted.out(),
        months=forecast_months, won_months=won_months, won=won, lost=lost,
        win_rate=share(won, won + lost), won_amount=won_amount.out(), average_won=average,
        average_cycle_days=round(sum(cycle) / len(cycle), 1) if cycle else None)


# ---------- goals ----------

GOALS = (("contacts", "Ліди, з якими був контакт", "лідів"),
         ("demos", "Створені демо", "демо"),
         ("proposals", "Надіслані КП", "КП"),
         ("clients", "Нові клієнти", "клієнтів"),
         ("revenue", "Виграні угоди, сума", "money"))


def goals(db: Session, *, tz_offset: int, now: datetime) -> GoalsOut:
    targets = get_goals(db)
    settings = get_sales_settings(db)
    currency = settings.default_currency
    today = to_local(now, tz_offset).date()
    month = months.first_day(today)
    start, end = months.bounds(month, tz_offset)
    days_total = (months.shift(month, 1) - month).days
    days_passed = (today - month).days + 1
    live = live_conditions()

    def count(statement) -> int:
        return int(db.execute(statement).scalar() or 0)

    contacts = count(
        select(func.count(distinct(I.business_id)))
        .select_from(INTERACTIONS.join(Business, Business.id == I.business_id))
        .where(*live, I.kind.in_(CONTACT_KINDS), I.occurred_at >= start, I.occurred_at < end))
    demos = count(select(func.count(DemoSite.id))
                  .join(Business, Business.id == DemoSite.business_id)
                  .where(*live, DemoSite.created_at >= start, DemoSite.created_at < end))
    proposals = count(select(func.count(Proposal.id))
                      .join(Business, Business.id == Proposal.business_id)
                      .where(*live, Proposal.sent_at >= start, Proposal.sent_at < end))
    became = (select(ActivityLog.business_id).join(Business, Business.id == ActivityLog.business_id)
              .where(*live, ActivityLog.field == "crm_status",
                     ActivityLog.new_value == CrmStatus.CLIENT,
                     ActivityLog.created_at >= start, ActivityLog.created_at < end))
    won_ids = (select(Deal.business_id).join(Business, Business.id == Deal.business_id)
               .where(*live, Deal.stage == DealStage.WON, Deal.closed_at >= start,
                      Deal.closed_at < end))
    clients = count(select(func.count()).select_from(union(became, won_ids).subquery()))
    revenue = Amount(currency, settings.rates, set())
    for amount, code in db.execute(
            select(Deal.amount_minor, Deal.currency).join(Business, Business.id == Deal.business_id)
            .where(*live, Deal.stage == DealStage.WON, Deal.closed_at >= start,
                   Deal.closed_at < end)):
        revenue.add(amount, code)
    actual = {"contacts": contacts, "demos": demos, "proposals": proposals, "clients": clients,
              "revenue": revenue.minor}
    items = []
    for key, label, unit in GOALS:
        target = getattr(targets, key)
        if key == "revenue" and target is not None:
            target *= 100  # whole units -> minor units, as every amount in the API
        items.append(GoalProgress(
            key=key, label=label, unit=unit, target=target, actual=actual[key],
            share=share(actual[key], target) if target else None,
            expected=round(target * days_passed / days_total, 2) if target else None,
            other=dict(sorted(revenue.other.items())) if key == "revenue" else {}))
    return GoalsOut(month=months.key(month), label=months.label(month), days_passed=days_passed,
                    days_total=days_total, currency=currency, items=items)


# ---------- the page ----------

def notes(period: Period) -> list[str]:
    return [
        "Воронка: ліди, додані за період, і найдальший крок кожного з них станом на зараз. "
        "Кроки рахуються незалежно, тому наступний крок інколи більший за попередній "
        "(наприклад, демо створили без запису про контакт).",
        "Канали й результати: взаємодії (без нотаток), що відбулися за період. Частка "
        "відповідей — ліди з відповіддю серед лідів, з якими був контакт цим каналом.",
        "«Демо переглянуто» — за лічильником публічного сервера: один перегляд з адреси на "
        "30 хвилин, без ботів і локальних відкриттів; твої перегляди через тунель теж "
        "рахуються. Це орієнтир, а не точна статистика.",
        "Прогноз: відкриті угоди зараз за очікуваною датою закриття; зважена сума = сума × "
        "ймовірність етапу або угоди. Валюти переводяться за курсами з налаштувань пропозицій.",
        "Цілі — на поточний місяць для всієї бази, без фільтрів сторінки.",
        f"Часовий пояс: {period.zone_label}.",
    ]


def build_analytics(db: Session, filters: LeadFilters, period: Period, *,
                    now: Optional[datetime] = None) -> AnalyticsOut:
    ensure_ready(db)
    now = now or utcnow()
    filters = replace(filters, created_from=None, created_to=None, tz_offset=period.tz_offset)
    scope = conditions_for(filters)
    base = conditions_for(replace(filters, created_from=period.start, created_to=period.end))
    channel_rows, outcome_rows = channels(db, scope, period)
    applied = [AppliedFilter(label="Період", value=period.label)]
    applied += [AppliedFilter(label=label, value=value)
                for label, value in describe_filters(db, filters)]
    return AnalyticsOut(
        generated_at=now,
        period=PeriodOut(key=period.key, label=period.label, start=period.start, end=period.end,
                         date_from=period.date_from, date_to=period.date_to,
                         tz_offset=period.tz_offset, zone=period.zone_label),
        filters=applied,
        funnel=funnel(db, base),
        channels=channel_rows,
        outcomes=outcome_rows,
        forecast=forecast(db, scope, period, now=now),
        goals=goals(db, tz_offset=period.tz_offset, now=now),
        notes=notes(period),
    )
