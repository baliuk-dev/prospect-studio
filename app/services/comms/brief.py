"""Pre-contact brief: everything worth knowing before calling or writing to a lead,
gathered from the card (status, score, website check, contacts, history, reminders,
demo, tags) and the argument library. Only stored facts are shown; nothing is guessed.
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import DemoSite
from app.models.communications import ArgumentKind, Channel, Direction, Outcome
from app.models.crm import CrmStatus, InteractionKind, Priority
from app.models.verification import WebsiteStatus
from app.schemas.comms import BriefContact, BriefDemo, BriefInteraction, BriefOut
from app.services.comms import links
from app.services.comms.arguments import list_arguments
from app.services.comms.common import ensure_ready
from app.services.crm.leads import lead_detail
from app.services.crm.timeutil import to_utc
from app.workers.timeutil import as_utc

NO_SITE = (WebsiteStatus.WEBSITE_NOT_FOUND, WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE)
WITHOUT_ANSWER = (Outcome.NO_ANSWER, Outcome.SENT)
LIMIT = 4


def _day(value) -> str:
    """A date in the computer's local time (the app runs on the user's own computer)."""
    return as_utc(value).astimezone().strftime("%d.%m.%Y")


def _demo(db: Session, business_id: int, settings: Settings,
          origin: Optional[str]) -> Optional[BriefDemo]:
    from app.services.demo_studio.ownership import demo_tables_ready
    from app.services.publishing.client_link import for_business

    if not demo_tables_ready(db):
        return None
    link = for_business(db, settings, business_id, origin)
    demo = db.get(DemoSite, link.demo_id) if link.demo_id else None
    if demo is None:
        return None
    return BriefDemo(id=demo.id, title=demo.title, status=demo.status, share_url=link.url,
                     updated_at=as_utc(demo.updated_at), link=link)


def _streak(history) -> list:
    """Outgoing attempts without an answer since the last reply (newest first)."""
    streak = []
    for item in history:
        if item.direction == Direction.INBOUND or item.kind == InteractionKind.CLIENT_REPLY \
                or item.outcome in Outcome.RESPONSES:
            break
        if item.direction == Direction.OUTBOUND and item.outcome in WITHOUT_ANSWER:
            streak.append(item)
    return streak


def _attempts(history) -> int:
    return len(_streak(history))


def _recommend(history, channels: list[str], attempts: int
               ) -> tuple[Optional[str], Optional[str]]:
    if not channels:
        return None, None
    for item in history:
        if item.channel in channels and (item.direction == Direction.INBOUND
                                         or item.outcome in Outcome.RESPONSES):
            return item.channel, f"Клієнт уже відповідав через {Channel.LABELS[item.channel]}"
    streak = _streak(history)
    last = next((item.channel for item in streak if item.channel), None)
    if attempts >= 2 and last in channels and len(channels) > 1:
        tried = {item.channel for item in streak if item.channel}
        untried = [channel for channel in channels if channel not in tried]
        other = untried[0] if untried else next(c for c in channels if c != last)
        same = sum(1 for item in streak if item.channel == last)
        if same == attempts:
            reason = f"{attempts} спроби через {Channel.LABELS[last]} без відповіді"
        else:
            reason = f"{attempts} спроби без відповіді (востаннє — {Channel.LABELS[last]})"
        return other, f"{reason} — спробуй {Channel.LABELS[other]}"
    return channels[0], "Основний доступний контакт"


def build_brief(db: Session, business_id: int, settings: Settings,
                origin: Optional[str]) -> BriefOut:
    ensure_ready(db)
    lead = lead_detail(db, business_id)
    dnc = lead.crm_status == CrmStatus.DO_NOT_CONTACT
    contacts = [BriefContact(id=c.id, type=c.type, value=c.value, is_primary=c.is_primary,
                             channels=list(links.channels_of(c))) for c in lead.contacts]
    channels = links.available(lead.contacts)
    history = sorted(lead.interactions, key=lambda i: (to_utc(i.occurred_at), i.id),
                     reverse=True)
    attempts = _attempts(history)
    recommended, reason = (None, None) if dnc else _recommend(history, channels, attempts)
    last = [BriefInteraction(
        occurred_at=item.occurred_at, kind=item.kind,
        kind_label=InteractionKind.LABELS.get(item.kind, item.kind), channel=item.channel,
        direction=item.direction, outcome=item.outcome,
        outcome_label=Outcome.LABELS.get(item.outcome) if item.outcome else None,
        text=item.text[:300]) for item in history[:3]]
    open_reminders = [r for r in lead.reminders if not r.is_done]
    next_action = open_reminders[0] if open_reminders else None
    demo = _demo(db, lead.id, settings, origin)

    website = lead.website
    status = website.website_status if website else lead.website_status
    website_label = WebsiteStatus.LABELS.get(status, WebsiteStatus.UNCHECKED_LABEL) \
        if status else WebsiteStatus.UNCHECKED_LABEL
    checked_at = website.website_checked_at if website else None

    score = lead.score_detail
    reasons: list[str] = []
    if score is not None and not score.excluded_reason:
        best = sorted((f for f in score.factors if f.known and f.points > 0),
                      key=lambda f: f.points, reverse=True)[:3]
        reasons = [f"{f.label}: {f.detail}" for f in best]

    points: list[str] = []
    warnings: list[str] = []
    if dnc:
        warnings.append("Бізнес просив не контактувати: будь-який вихідний контакт "
                        "заблоковано (лише вхідні відповіді й нотатки)")
    if not lead.contacts:
        warnings.append("Немає жодного контакту — додай телефон, e-mail або профіль")
    elif not channels:
        warnings.append("Контакти є, але жоден не відкривається напряму — перевір їх")
    if lead.crm_status == CrmStatus.CLIENT:
        warnings.append("Це вже клієнт")
    elif lead.crm_status == CrmStatus.REJECTED:
        warnings.append("Лід відхилено — перед контактом перевір причину в історії")
    if status in NO_SITE:
        points.append("Сайту немає" + (f" (перевірено {_day(checked_at)})"
                                       if checked_at else "")
                      + " — головна пропозиція: сайт, почни з демо")
    elif status == WebsiteStatus.WEBSITE_FOUND:
        points.append(f"Сайт є ({lead.website_url or website.website_url or 'адреса в картці'})"
                      " — можна запропонувати оновлення чи редизайн")
    elif status == WebsiteStatus.WEBSITE_BROKEN:
        points.append("Сайт не працює — запропонуй відновити або зробити новий")
    else:
        points.append("Сайт ще не перевірено — перевір перед контактом")
    if demo is not None and demo.share_url:
        if demo.link is not None and demo.link.outdated:
            points.append("Демо-сайт опубліковано, але його змінено після публікації: онови "
                          "публікацію, перш ніж надсилати посилання")
        else:
            points.append("Демо-сайт готовий: надішли посилання (шаблон «Демо-сайт готовий»)")
    elif demo is not None and demo.link is not None and demo.link.state == "local_only":
        points.append("Демо-сайт є, але його посилання відкривається лише на цьому "
                      "комп'ютері — клієнту його надсилати не можна")
    elif demo is not None:
        points.append("Демо-сайт є, але ще не опублікований для клієнта")
    if last:
        item = last[0]
        what = item.outcome_label or item.kind_label
        via = f" через {Channel.LABELS[item.channel]}" if item.channel else ""
        points.append(f"Останній контакт {_day(item.occurred_at)}{via}: {what}")
    else:
        points.append("Це буде перший контакт")
    if attempts >= 3:
        warnings.append(f"{attempts} спроби без відповіді поспіль — можливо, варто "
                        "зробити паузу або змінити канал")
    if next_action is not None:
        points.append(f"Заплановано: {next_action.text} ({_day(next_action.due_at)})")

    arguments = list_arguments(db, category_id=lead.category_id, kind=ArgumentKind.ARGUMENT,
                               active_only=True, limit=LIMIT)
    objections = list_arguments(db, category_id=lead.category_id,
                                kind=ArgumentKind.OBJECTION, active_only=True, limit=LIMIT)
    tags = [tag.name for tag in lead.tags]

    out = BriefOut(
        business_id=lead.id, name=lead.name, category_name=lead.category_name,
        city_name=lead.city_name, crm_status=lead.crm_status,
        crm_status_label=CrmStatus.LABELS.get(lead.crm_status, lead.crm_status),
        priority_label=Priority.LABELS.get(lead.priority, lead.priority),
        do_not_contact=dnc, score=score.score if score else None,
        score_tier_label=score.tier_label if score else None, score_reasons=reasons,
        website_label=website_label, website_url=lead.website_url,
        website_checked_at=as_utc(checked_at) if checked_at else None, contacts=contacts,
        channels=[] if dnc else channels, recommended_channel=recommended,
        recommended_reason=reason, last_interactions=last,
        attempts_without_answer=attempts, next_action=next_action, demo=demo,
        talking_points=points, warnings=warnings, arguments=arguments,
        objections=objections, tags=tags, text="")
    out.text = brief_text(out)
    return out


def brief_text(brief: BriefOut) -> str:
    """Plain text for the clipboard (notes, a colleague, a messenger)."""
    lines = [f"Бриф: {brief.name}"]
    about = " · ".join(x for x in (brief.category_name, brief.city_name) if x)
    if about:
        lines.append(about)
    lines.append(f"Статус: {brief.crm_status_label}; пріоритет: {brief.priority_label}")
    if brief.score is not None:
        lines.append(f"Оцінка: {brief.score} ({brief.score_tier_label})")
    lines.append(f"Сайт: {brief.website_label}")
    if brief.recommended_channel:
        lines.append(f"Канал: {Channel.LABELS[brief.recommended_channel]} — "
                     f"{brief.recommended_reason}")
    for title, items in (("Увага", brief.warnings), ("Головне", brief.talking_points)):
        if items:
            lines.append("")
            lines.append(f"{title}:")
            lines.extend(f"- {item}" for item in items)
    if brief.arguments:
        lines.append("")
        lines.append("Аргументи:")
        lines.extend(f"- {a.title}: {a.body}" for a in brief.arguments)
    if brief.objections:
        lines.append("")
        lines.append("Заперечення:")
        lines.extend(f"- «{a.title}» → {a.body}" for a in brief.objections)
    return "\n".join(lines)
