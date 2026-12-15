"""Sales progress of a lead (stage 12.4): seven steps, from the stored facts only.

Nothing here changes data. Every step is one of:
- done:          a stored fact shows it (the evidence names the fact and its date);
- probable:      only indirect facts («Ймовірно…»), e.g. a published demo and a contact
                 after the publication, but no link in the text of that contact;
- not_confirmed: no fact shows it («Не підтверджено»);
- lost:          only for «Угода закрита»: a refusal or «Не контактувати».

A created demo is not a sent demo: «Демо надіслане» needs an outgoing contact with the
demo link in its text or the client's feedback on the demo page (done), or indirect facts
(probable). The CRM status is never changed here; a status chosen by the person counts as
a fact only where it says so («Зацікавлений» and further: the contact is established).

The current step is the one after the furthest done (or probable) step; the next action
names it with one button (a page or an action of the card — nothing runs by itself).
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Business, BusinessSource, DemoSite, Job, Reminder
from app.models.business import ContactSource
from app.models.communications import Channel, Outcome
from app.models.crm import CrmStatus, InteractionKind
from app.models.verification import WebsiteStatus
from app.schemas.crm import InteractionOut
from app.schemas.workflow import NextAction, ProgressStep, SalesProgressOut
from app.services.comms.recommend import _is_answer, _is_outgoing
from app.services.crm.common import get_lead
from app.services.crm.interactions import list_interactions
from app.services.crm.timeutil import to_utc
from app.services.verification.service import is_manual_status
from app.workers.timeutil import as_utc

STEPS = (
    ("found", "Бізнес знайдений"),
    ("site_checked", "Сайт перевірений"),
    ("contacted", "Контакт встановлений"),
    ("demo_created", "Демо створене"),
    ("demo_sent", "Демо надіслане"),
    ("proposal", "КП підготовлена"),
    ("deal_closed", "Угода закрита"),
)
DONE, PROBABLE, NOT_CONFIRMED, LOST = "done", "probable", "not_confirmed", "lost"
STATE_LABELS = {DONE: "Зроблено", PROBABLE: "Ймовірно", NOT_CONFIRMED: "Не підтверджено",
                LOST: "Відмова"}
PROBABLE_LABELS = {"demo_sent": "Ймовірно надіслано", "contacted": "Ймовірно"}
# A status the person chose that means a two-way contact took place.
CONTACT_STATUSES = (CrmStatus.INTERESTED, CrmStatus.NEGOTIATION, CrmStatus.CLIENT)
# Older records without a direction: a meeting / an agreement is a contact by itself.
TALK_KINDS = (InteractionKind.MEETING, InteractionKind.AGREEMENT,
              InteractionKind.NEGOTIATION_RESULT)
SOURCE_LABELS = {ContactSource.OSM: "OpenStreetMap", "import": "імпорт файлу",
                 ContactSource.MANUAL: "додано вручну"}
SENT_STATES = ("SENT", "ACCEPTED", "REJECTED", "EXPIRED")


def _day(value: Optional[datetime]) -> str:
    return to_utc(value).astimezone().strftime("%d.%m.%Y") if value else ""


@dataclass
class Facts:
    business: Business
    history: list[InteractionOut]
    demos: list[DemoSite] = field(default_factory=list)
    publications: list = field(default_factory=list)
    feedback: list = field(default_factory=list)
    proposals: list = field(default_factory=list)
    deals: list = field(default_factory=list)
    open_reminder: Optional[Reminder] = None


def _step(key: str, state: str, evidence: Optional[str] = None,
          at: Optional[datetime] = None) -> ProgressStep:
    label = dict(STEPS)[key]
    state_label = PROBABLE_LABELS.get(key, STATE_LABELS[PROBABLE]) if state == PROBABLE \
        else STATE_LABELS[state]
    return ProgressStep(key=key, label=label, state=state, state_label=state_label,
                        evidence=evidence, at=as_utc(at) if at else None)


# ---------- the facts ----------

def _load(db: Session, business: Business) -> Facts:
    from app.services.demo_studio.ownership import demo_tables_ready
    from app.services.publishing import common as publishing
    from app.services.sales import common as sales

    history = sorted(list_interactions(db, business.id),
                     key=lambda i: (to_utc(i.occurred_at), i.id), reverse=True)
    facts = Facts(business=business, history=history)
    if demo_tables_ready(db):
        facts.demos = list(db.scalars(select(DemoSite).where(DemoSite.business_id == business.id)
                                      .order_by(DemoSite.created_at.desc(), DemoSite.id.desc())))
        if publishing.ready(db):
            from app.models.publishing import DemoFeedback, DemoPublication

            facts.publications = list(db.scalars(select(DemoPublication).where(
                DemoPublication.business_id == business.id).order_by(DemoPublication.id)))
            facts.feedback = list(db.scalars(select(DemoFeedback).where(
                DemoFeedback.business_id == business.id)
                .order_by(DemoFeedback.received_at.desc(), DemoFeedback.id.desc())))
    if sales.ready(db):
        from app.models.sales import Deal, Proposal

        facts.proposals = list(db.scalars(select(Proposal).where(
            Proposal.business_id == business.id).order_by(Proposal.id.desc())))
        facts.deals = list(db.scalars(select(Deal).where(Deal.business_id == business.id)
                                      .order_by(Deal.id.desc())))
    facts.open_reminder = db.scalar(select(Reminder).where(
        Reminder.business_id == business.id, Reminder.is_done.is_(False))
        .order_by(Reminder.due_at, Reminder.id).limit(1))
    return facts


def _found(db: Session, facts: Facts) -> ProgressStep:
    business = facts.business
    sources = list(db.scalars(select(BusinessSource).where(
        BusinessSource.business_id == business.id).order_by(BusinessSource.id)))
    with_job = next((s for s in reversed(sources) if s.job_id), None)
    if with_job is not None:
        job = db.get(Job, with_job.job_id)
        title = f" «{job.title}»" if job is not None and job.title else ""
        evidence = f"Знайдено пошуком #{with_job.job_id}{title}"
    elif sources:
        evidence = "Джерело: " + ", ".join(dict.fromkeys(
            SOURCE_LABELS.get(s.source, s.source) for s in sources))
    else:
        evidence = "Додано вручну"
    return _step("found", DONE, evidence, business.created_at)


def _site(db: Session, facts: Facts) -> ProgressStep:
    business = facts.business
    status = business.website_status
    if status is None:
        return _step("site_checked", NOT_CONFIRMED, "Сайт ще не перевіряли")
    label = WebsiteStatus.LABELS.get(status, status)
    if status == WebsiteStatus.UNCERTAIN:
        return _step("site_checked", NOT_CONFIRMED,
                     "Перевірка не визначила, чи є сайт («Невизначено»): потрібне ручне рішення",
                     business.website_checked_at)
    manual = " · вручну" if is_manual_status(db, business) \
        and status != WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE else ""
    return _step("site_checked", DONE, f"{label}{manual}", business.website_checked_at)


def _describe(item: InteractionOut) -> str:
    parts = [Channel.LABELS.get(item.channel, "") if item.channel else
             InteractionKind.LABELS.get(item.kind, item.kind)]
    if item.outcome:
        parts.append(Outcome.LABELS.get(item.outcome, item.outcome).lower())
    return ": ".join(p for p in parts if p)


def _contacted(facts: Facts) -> ProgressStep:
    history = facts.history
    status = facts.business.crm_status
    answer = next((i for i in history if _is_answer(i) or (
        i.direction is None and i.kind in TALK_KINDS)), None)
    if answer is not None:
        verb = "Клієнт відповів" if _is_answer(answer) else "Розмова з клієнтом"
        return _step("contacted", DONE, f"{verb} {_day(answer.occurred_at)} ({_describe(answer)})",
                     answer.occurred_at)
    if status in CONTACT_STATUSES:
        return _step("contacted", DONE,
                     f"CRM-статус «{CrmStatus.LABELS[status]}»")
    legacy_call = next((i for i in history if i.kind == InteractionKind.CALL
                        and i.direction is None and i.outcome is None), None)
    if legacy_call is not None:
        return _step("contacted", PROBABLE,
                     f"Записано телефонну розмову {_day(legacy_call.occurred_at)} без результату",
                     legacy_call.occurred_at)
    outgoing = [i for i in history if _is_outgoing(i)]
    if outgoing:
        last = outgoing[0]
        tries = len(outgoing)
        return _step("contacted", NOT_CONFIRMED,
                     f"Спроб контакту: {tries}, остання {_day(last.occurred_at)} "
                     f"({_describe(last)}) — відповіді не записано", last.occurred_at)
    if status == CrmStatus.CONTACTED:
        return _step("contacted", PROBABLE,
                     "CRM-статус «Зв'язалися», але в історії немає жодного запису")
    return _step("contacted", NOT_CONFIRMED, "Контактів із лідом ще не записано")


def _demo_created(facts: Facts) -> ProgressStep:
    if not facts.demos:
        return _step("demo_created", NOT_CONFIRMED, "Демо-сайту ще немає")
    latest = facts.demos[0]
    more = f" (усього {len(facts.demos)})" if len(facts.demos) > 1 else ""
    return _step("demo_created", DONE, f"«{latest.title}»{more}", latest.created_at)


def _markers(facts: Facts) -> list[str]:
    """Parts of the demo links that only these links contain (the token / the slug)."""
    found = [f"/d/{row.token}" for row in facts.publications if row.token]
    found += [f"/p/{demo.public_slug}" for demo in facts.demos if demo.public_slug]
    return found


def _published_at(facts: Facts) -> Optional[datetime]:
    moments = [as_utc(row.published_at) for row in facts.publications if row.published_at]
    moments += [as_utc(demo.public_created_at) for demo in facts.demos
                if demo.public_created_at]
    return min(moments) if moments else None


def _demo_sent(facts: Facts) -> ProgressStep:
    if not facts.demos:
        return _step("demo_sent", NOT_CONFIRMED, "Демо ще не створене")
    if facts.feedback:
        first = facts.feedback[0]
        return _step("demo_sent", DONE,
                     f"Клієнт залишив відгук на демо {_day(first.received_at)}", first.received_at)
    markers = _markers(facts)
    outgoing = [i for i in facts.history if _is_outgoing(i)]
    for item in outgoing:
        if any(marker in (item.text or "") for marker in markers):
            return _step("demo_sent", DONE,
                         f"Посилання на демо надіслано {_day(item.occurred_at)} "
                         f"({_describe(item)})", item.occurred_at)
    sent_with_demo = next((p for p in facts.proposals if p.demo_site_id and p.sent_at
                           and p.status in SENT_STATES), None)
    if sent_with_demo is not None:
        return _step("demo_sent", PROBABLE,
                     f"Демо додано до {sent_with_demo.number}, надісланої "
                     f"{_day(sent_with_demo.sent_at)}", sent_with_demo.sent_at)
    published = _published_at(facts)
    if published is not None:
        after = [i for i in outgoing if to_utc(i.occurred_at) >= published]
        if after:
            return _step("demo_sent", PROBABLE,
                         f"Після публікації демо ({_day(published)}) був контакт "
                         f"{_day(after[0].occurred_at)}, але посилання в тексті немає",
                         after[0].occurred_at)
        viewed = [row for row in facts.publications if (row.views_count or 0) > 0]
        if viewed:
            views = sum(row.views_count or 0 for row in viewed)
            last = max((as_utc(row.last_viewed_at) for row in viewed if row.last_viewed_at),
                       default=None)
            return _step("demo_sent", PROBABLE,
                         f"Публічну сторінку демо відкривали {views} раз(и)"
                         + (f", останній — {_day(last)}" if last else ""), last)
        return _step("demo_sent", NOT_CONFIRMED,
                     f"Демо опубліковане {_day(published)}, надсилання не записано")
    return _step("demo_sent", NOT_CONFIRMED,
                 "Демо створене, але не опубліковане й не надіслане")


def _live_proposals(facts: Facts) -> list:
    return [p for p in facts.proposals if p.status != "CANCELLED"]


def _proposal(facts: Facts) -> ProgressStep:
    from app.models.sales import ProposalStatus

    live = _live_proposals(facts)
    if not live:
        cancelled = next((p for p in facts.proposals), None)
        extra = f" ({cancelled.number} скасована)" if cancelled is not None else ""
        return _step("proposal", NOT_CONFIRMED, f"Комерційної пропозиції ще немає{extra}")
    latest = live[0]
    label = ProposalStatus.LABELS.get(latest.status, latest.status).lower()
    when = latest.sent_at if latest.sent_at and latest.status in SENT_STATES \
        else latest.created_at
    text = f"{latest.number}: {label}"
    if latest.sent_at and latest.status in SENT_STATES:
        text += f" {_day(latest.sent_at)}"
    return _step("proposal", DONE, text, when)


def _deal(facts: Facts) -> tuple[ProgressStep, Optional[str]]:
    from app.models.sales import DealStage

    status = facts.business.crm_status
    accepted = next((p for p in facts.proposals if p.status == "ACCEPTED"), None)
    if accepted is not None:
        return _step("deal_closed", DONE, f"Клієнт прийняв {accepted.number}",
                     accepted.decided_at), "won"
    won = next((d for d in facts.deals if d.stage == DealStage.WON), None)
    if won is not None:
        return _step("deal_closed", DONE, f"Угода «{won.title}» виграна", won.closed_at), "won"
    if status == CrmStatus.CLIENT:
        return _step("deal_closed", DONE, "CRM-статус «Клієнт»"), "won"
    if status == CrmStatus.DO_NOT_CONTACT:
        step = _step("deal_closed", LOST, "Бізнес просив не контактувати")
        step.state_label = CrmStatus.LABELS[CrmStatus.DO_NOT_CONTACT]
        return step, "dnc"
    if status == CrmStatus.REJECTED:
        return _step("deal_closed", LOST, f"CRM-статус «{CrmStatus.LABELS[status]}»"), "lost"
    open_deals = [d for d in facts.deals if d.stage in DealStage.OPEN]
    lost = next((d for d in facts.deals if d.stage == DealStage.LOST), None)
    if lost is not None and not open_deals and not any(
            p.status in ("DRAFT", "SENT") for p in facts.proposals):
        reason = f": {lost.lost_reason}" if lost.lost_reason else ""
        return _step("deal_closed", LOST, f"Угода «{lost.title}» програна{reason}",
                     lost.closed_at), "lost"
    return _step("deal_closed", NOT_CONFIRMED, "Угоду ще не закрито"), None


# ---------- the next action ----------

def _reminder_note(facts: Facts) -> str:
    row = facts.open_reminder
    if row is None:
        return ""
    return f" Заплановано: «{row.text}» на {_day(row.due_at)}."


def _next(db: Session, settings: Settings, origin: Optional[str], facts: Facts,
          steps: list[ProgressStep], current: Optional[str],
          closed: Optional[str]) -> Optional[NextAction]:
    business = facts.business
    lead_id = business.id
    if closed == "dnc":
        return NextAction(action="none", label="Контакт заблоковано",
                          reason="Бізнес просив не контактувати: дзвінки, повідомлення й "
                                 "пропозиції заблоковано. Можна лише записати вхідну відповідь.")
    if closed == "lost":
        return NextAction(action="log_result", label="Лід відмовився",
                          reason="Повторний контакт не рекомендовано. Якщо клієнт повернувся — "
                                 "запиши його відповідь.", button="Записати відповідь")
    if closed == "won":
        return NextAction(action="none", label="Угоду закрито",
                          reason="Це вже клієнт: продажі за цим лідом завершено.")
    if current == "site_checked":
        uncertain = business.website_status == WebsiteStatus.UNCERTAIN
        return NextAction(
            action="verify", label="Переглянути сайт вручну" if uncertain else "Перевірити сайт",
            reason=("Автоматична перевірка не визначила, чи є в бізнесу сайт: подивись у Google "
                    "і прийми рішення" if uncertain else
                    "Ще невідомо, чи є в бізнесу власний сайт"),
            button="Відкрити перевірку", href=f"/verification?business={lead_id}&review=1")
    if current == "contacted":
        return _contact_action(db, settings, origin, facts)
    if current == "demo_created":
        has_site = business.website_status == WebsiteStatus.WEBSITE_FOUND
        return NextAction(
            action="create_demo", label="Створити демо",
            reason=("У бізнесу є сайт: демо — за бажанням, як варіант редизайну"
                    if has_site else "Контакт є: покажи клієнту, яким може бути його сайт"),
            button="Створити демо", href=f"/demo-studio?business_id={lead_id}")
    if current == "demo_sent":
        return _demo_action(db, settings, origin, facts)
    if current == "proposal":
        probable = next((s for s in steps if s.key == "demo_sent"), None)
        if probable is not None and probable.state == PROBABLE:
            reason = ("Демо, ймовірно, надіслане: час назвати ціну й умови. Надсилання не "
                      "підтверджено записом — запиши результат, якщо надсилав.")
        else:
            reason = "Демо надіслане: час назвати ціну й умови."
        return NextAction(action="proposal_new", label="Підготувати КП",
                          reason=reason,
                          button="Підготувати КП", href=f"/proposals?business_id={lead_id}")
    if current == "deal_closed":
        return _deal_action(facts)
    return None


def _contact_action(db: Session, settings: Settings, origin: Optional[str],
                    facts: Facts) -> NextAction:
    from app.services.comms import common as comms
    from app.services.comms.recommend import recommend

    note = _reminder_note(facts)
    if not comms.ready(db):
        return NextAction(action="log_result", label="Зв'язатися з лідом",
                          reason="Контактів ще не записано." + note,
                          button="Записати результат")
    rec = recommend(db, facts.business.id, settings, origin)
    if rec.intent == "demo_ready":
        return NextAction(action="send_demo", label="Надіслати демо", reason=rec.reason + note,
                          button="Надіслати демо", intent="demo_ready", demo_id=rec.demo_id)
    if rec.intent in ("intro", "follow_up"):
        label = "Зв'язатися: знайомство" if rec.intent == "intro" else "Нагадати про себе"
        return NextAction(action="connect", label=label, reason=rec.reason + note,
                          button="Зв'язатися за шаблоном", intent=rec.intent)
    return NextAction(action="log_result", label="Дочекатися відповіді",
                      reason=(rec.reason or "Відповіді ще немає") + note,
                      button="Записати результат")


def _demo_action(db: Session, settings: Settings, origin: Optional[str],
                 facts: Facts) -> NextAction:
    from app.services.publishing.client_link import for_business

    link = for_business(db, settings, facts.business.id, origin)
    demo = facts.demos[0]
    if link.url is None:
        return NextAction(action="publish_demo", label="Опублікувати демо",
                          reason=link.hint or "Демо ще не опубліковане для клієнта",
                          button="Відкрити демо", href=f"/demo-studio/{link.demo_id or demo.id}",
                          demo_id=link.demo_id or demo.id)
    title = link.demo_title or demo.title
    reason = f"Демо «{title}» готове для клієнта, але надсилання не записано"
    if link.outdated:
        reason += ". Демо змінено після публікації: спершу онови публікацію"
    return NextAction(action="send_demo", label="Надіслати демо", reason=reason,
                      button="Надіслати демо", intent="demo_ready", demo_id=link.demo_id)


def _deal_action(facts: Facts) -> NextAction:
    live = _live_proposals(facts)
    latest = live[0] if live else None
    note = _reminder_note(facts)
    if latest is None:
        return NextAction(action="proposal_new", label="Підготувати КП",
                          reason="Пропозиції ще немає.", button="Підготувати КП",
                          href=f"/proposals?business_id={facts.business.id}")
    href = f"/proposals/{latest.id}"
    if latest.status == "DRAFT":
        return NextAction(action="proposal_open", label="Надіслати КП",
                          reason=f"{latest.number} — чернетка: надішли її клієнту й натисни "
                                 "«Позначити надісланою»",
                          button=f"Відкрити {latest.number}", href=href, proposal_id=latest.id)
    if latest.status == "SENT":
        sent = latest.sent_at
        answer = next((i for i in facts.history if _is_answer(i) and sent
                       and to_utc(i.occurred_at) >= to_utc(sent)), None)
        if answer is not None:
            return NextAction(action="log_result", label="Домовитися про угоду",
                              reason=f"Клієнт відповів після КП {_day(answer.occurred_at)}: "
                                     "зафіксуй рішення (прийняв / відмовився)." + note,
                              button=f"Відкрити {latest.number}", href=href,
                              proposal_id=latest.id)
        if facts.open_reminder is not None:
            return NextAction(action="reminders", label="Чекати відповіді на КП",
                              reason=f"{latest.number} надіслано {_day(sent)}." + note,
                              button="Наступні дії", proposal_id=latest.id)
        return NextAction(action="plan", label="Нагадати про КП",
                          reason=f"{latest.number} надіслано {_day(sent)}, наступну дію не "
                                 "заплановано", button="Запланувати дію", proposal_id=latest.id)
    if latest.status == "EXPIRED":
        return NextAction(action="proposal_open", label="Оновити КП",
                          reason=f"Термін дії {latest.number} минув: зв'яжись із клієнтом і "
                                 "запропонуй нову версію", button=f"Відкрити {latest.number}",
                          href=href, proposal_id=latest.id)
    if latest.status == "REJECTED":
        return NextAction(action="proposal_new", label="Нова пропозиція",
                          reason=f"Клієнт відхилив {latest.number}: підготуй інший варіант або "
                                 "закрий угоду", button="Нова пропозиція",
                          href=f"/proposals?business_id={facts.business.id}")
    return NextAction(action="proposal_open", label="Переглянути КП",
                      reason=f"{latest.number}", button=f"Відкрити {latest.number}", href=href,
                      proposal_id=latest.id)


# ---------- the answer ----------

def progress(db: Session, business_id: int, settings: Settings,
             origin: Optional[str] = None) -> SalesProgressOut:
    business = get_lead(db, business_id)
    facts = _load(db, business)
    deal, closed = _deal(facts)
    steps = [_found(db, facts), _site(db, facts), _contacted(facts), _demo_created(facts),
             _demo_sent(facts), _proposal(facts), deal]
    current = None
    if closed is None:
        furthest = max(i for i, step in enumerate(steps) if step.state in (DONE, PROBABLE))
        if furthest + 1 < len(steps):
            current = steps[furthest + 1].key
            steps[furthest + 1].current = True
    out = SalesProgressOut(
        business_id=business.id, crm_status=business.crm_status,
        crm_status_label=CrmStatus.LABELS.get(business.crm_status, business.crm_status),
        steps=steps, current=current, closed=closed,
        done=sum(1 for step in steps if step.state == DONE))
    out.next_action = _next(db, settings, origin, facts, steps, current, closed)
    return out

