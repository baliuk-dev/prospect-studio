"""The recommended template of a lead (stage 12.2).

Rules over stored facts only (status, interactions with channel / direction / outcome,
the client demo link of stage 12.1, contacts). Nothing is sent and nothing is changed:
the card preselects the template and the channel, shows the reason and the text, and the
person may pick anything else.

Order of the rules:
1. DO_NOT_CONTACT → every contact action is blocked (no template, no channel).
2. A refusal — status «Відмова» or the latest client answer «Не цікаво» → no
   recommendation to contact again (the person still may, nothing is blocked).
3. A client → no first-contact template.
4. A demo published recently (DEMO_FRESH_DAYS) with no outgoing contact since then →
   «Демо-сайт готовий».
5. No contact with the lead yet → «Знайомство».
6. The client asked to call back, or the last outgoing attempt got no answer for
   FOLLOW_UP_DAYS or more → «Нагадування після паузи».
7. Otherwise (the client answered, or the last attempt is recent) → no template.

Templates have no fixed keys (the person may rename them): a template is found by the
start of its name (the starter templates of migration 0010), a niche template first;
«Демо-сайт готовий» falls back to any template with {{demo_link}}.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ValidationAppError
from app.models import DemoSite, MessageTemplate
from app.models.communications import Channel, Direction, Outcome, TemplateChannel
from app.models.crm import CrmStatus, InteractionKind
from app.schemas.comms import TemplateRecommendation
from app.schemas.crm import InteractionOut
from app.schemas.publishing import ClientLinkOut
from app.services.comms import links
from app.services.comms.brief import _recommend as recommend_channel
from app.services.comms.common import ensure_ready
from app.services.crm.common import get_lead
from app.services.crm.contacts import list_contacts
from app.services.crm.interactions import list_interactions
from app.services.crm.timeutil import to_utc
from app.workers.timeutil import as_utc

FOLLOW_UP_DAYS = 5
DEMO_FRESH_DAYS = 14
INTENTS = ("intro", "demo_ready", "follow_up")


@dataclass(frozen=True)
class Intent:
    label: str
    prefixes: tuple[str, ...]
    # Without a written channel: a call script fits too (first contact by phone).
    phone_script: bool = False


INTENT = {
    "intro": Intent("Знайомство", ("знайомство",), phone_script=True),
    "demo_ready": Intent("Демо-сайт готовий", ("демо-сайт готовий", "демо готове")),
    "follow_up": Intent("Нагадування після паузи", ("нагадування після паузи", "нагадування")),
}
FORCED_REASON = {
    "demo_ready": "Демо опубліковано: надішли клієнту посилання на нього",
    "intro": "Обрано знайомство",
    "follow_up": "Обрано нагадування після паузи",
}
# Outgoing contact before stage 11.3 has no direction: a call / message record counts.
CONTACT_KINDS = (InteractionKind.CALL, InteractionKind.MESSAGE, InteractionKind.MEETING)


def _day(value: datetime) -> str:
    return to_utc(value).astimezone().strftime("%d.%m.%Y")


def _days_since(value: datetime, now: datetime) -> int:
    return max(0, (now - to_utc(value)).days)


def _is_answer(item: InteractionOut) -> bool:
    return item.direction == Direction.INBOUND or item.kind == InteractionKind.CLIENT_REPLY \
        or item.outcome in Outcome.RESPONSES


def _is_outgoing(item: InteractionOut) -> bool:
    if item.direction == Direction.OUTBOUND:
        return True
    return item.direction is None and item.kind in CONTACT_KINDS and not _is_answer(item)


def _templates(db: Session, category_id: Optional[int]) -> list[MessageTemplate]:
    statement = select(MessageTemplate).where(MessageTemplate.is_active.is_(True))
    if category_id is not None:
        statement = statement.where((MessageTemplate.category_id == category_id)
                                    | MessageTemplate.category_id.is_(None))
    else:
        statement = statement.where(MessageTemplate.category_id.is_(None))
    return list(db.scalars(statement.order_by(MessageTemplate.category_id.is_(None),
                                              MessageTemplate.position, MessageTemplate.id)))


def _fits(template: MessageTemplate, channels: list[str]) -> bool:
    if template.channel == TemplateChannel.ANY:
        return any(channel in Channel.WRITTEN for channel in channels)
    return template.channel in channels


def find_template(templates: list[MessageTemplate], intent: str,
                  channels: list[str]) -> Optional[MessageTemplate]:
    """The template of an intent that can be used through the lead's channels."""
    spec = INTENT[intent]
    named = [t for t in templates if t.channel != Channel.PHONE
             and t.name.strip().casefold().startswith(spec.prefixes)]
    if intent == "demo_ready":
        named += [t for t in templates if t.channel != Channel.PHONE and t not in named
                  and "demo_link" in (t.body or "") + (t.subject or "")]
    found = next((t for t in named if _fits(t, channels)), None)
    if found is None and spec.phone_script and Channel.PHONE in channels \
            and not any(c in Channel.WRITTEN for c in channels):
        found = next((t for t in templates if t.channel == Channel.PHONE), None)
    return found or (named[0] if named else None)


def _channel_for(template: Optional[MessageTemplate], channels: list[str],
                 preferred: Optional[str]) -> Optional[str]:
    if template is None:
        return preferred
    if template.channel == TemplateChannel.ANY:
        order = ([preferred] if preferred else []) + channels
        return next((c for c in order if c in Channel.WRITTEN and c in channels), None)
    return template.channel if template.channel in channels else None


def _demo_link(db: Session, settings: Settings, business_id: int, origin: Optional[str],
               demo_id: Optional[int]) -> tuple[ClientLinkOut, Optional[DemoSite]]:
    from app.services.demo_studio.ownership import demo_tables_ready
    from app.services.publishing.client_link import for_business, for_demo

    if demo_id is not None:
        demo = db.get(DemoSite, demo_id) if demo_tables_ready(db) else None
        if demo is None or demo.business_id != business_id:
            raise ValidationAppError("Це демо не належить цьому ліду")
        return for_demo(db, settings, demo, origin), demo
    link = for_business(db, settings, business_id, origin)
    demo = db.get(DemoSite, link.demo_id) if link.demo_id else None
    return link, demo


def recommend(db: Session, business_id: int, settings: Settings, origin: Optional[str], *,
              intent: Optional[str] = None, demo_id: Optional[int] = None,
              now: Optional[datetime] = None) -> TemplateRecommendation:
    ensure_ready(db)
    if intent is not None and intent not in INTENTS:
        raise ValidationAppError("Невідомий тип рекомендації")
    business = get_lead(db, business_id)
    now = now or datetime.now(timezone.utc)
    out = TemplateRecommendation(business_id=business.id, intent="none", label="Без шаблону",
                                 reason="", forced=intent is not None)
    if business.crm_status == CrmStatus.DO_NOT_CONTACT:
        out.intent, out.label, out.contact_allowed = "blocked", "Контакт заблоковано", False
        out.recontact_advised = False
        out.reason = ("Бізнес просив не контактувати: дзвінки, повідомлення й шаблони "
                      "заблоковано. Можна лише записати вхідну відповідь.")
        return out

    contacts = list_contacts(db, business.id)
    channels = links.available(contacts)
    history = sorted(list_interactions(db, business.id),
                     key=lambda i: (to_utc(i.occurred_at), i.id), reverse=True)
    link, demo = _demo_link(db, settings, business.id, origin, demo_id)
    if demo is not None:
        out.demo_id = demo.id
    if not channels:
        out.warnings.append("Немає контакту, через який можна написати чи подзвонити: "
                            "додай телефон, e-mail або месенджер у «Контакти»")

    chosen = _rules(out, business.crm_status, history, link, demo, now)
    if intent is not None:
        if not out.recontact_advised:
            out.warnings.insert(0, out.reason)
        chosen, out.reason = intent, FORCED_REASON[intent]
    if chosen is None:
        return out
    if chosen == "demo_ready" and link.url is None:
        out.warnings.append(link.hint or "Демо ще не опубліковане для клієнта")
    elif chosen == "demo_ready" and link.outdated:
        out.warnings.append("Демо змінено після публікації: онови публікацію, перш ніж "
                            "надсилати посилання")

    out.intent, out.label = chosen, INTENT[chosen].label
    template = find_template(_templates(db, business.category_id), chosen, channels)
    preferred, _ = recommend_channel(history, channels, 0)
    if template is not None:
        out.template_id, out.template_name = template.id, template.name
    else:
        out.hint = (f"Шаблону «{INTENT[chosen].label}» немає серед активних: створи його в "
                    "Налаштування → Шаблони повідомлень (або обери інший шаблон вручну)")
    out.channel = _channel_for(template, channels, preferred)
    if template is not None and out.channel is None and channels:
        out.warnings.append(f"Шаблон «{template.name}» не підходить до жодного з контактів "
                            "цього ліда — обери канал і шаблон вручну")
    out.channel_label = Channel.LABELS.get(out.channel) if out.channel else None
    return out


def _rules(out: TemplateRecommendation, status: str, history: list[InteractionOut],
           link: ClientLinkOut, demo: Optional[DemoSite], now: datetime) -> Optional[str]:
    """The intent by the rules (None = no template), filling out.reason."""
    last_answer = next((item for item in history if _is_answer(item)), None)
    if status == CrmStatus.REJECTED:
        out.recontact_advised = False
        out.reason = ("Лід має статус «Відмова»: повторний контакт не рекомендовано. "
                      "Причина — в історії взаємодії")
        return None
    if last_answer is not None and last_answer.outcome == Outcome.NOT_INTERESTED:
        out.recontact_advised = False
        out.reason = (f"Клієнт відмовився {_day(last_answer.occurred_at)} («Не цікаво»): "
                      "повторний контакт не рекомендовано")
        return None
    if status == CrmStatus.CLIENT:
        out.reason = "Це вже клієнт: шаблони першого контакту не потрібні"
        return None

    outgoing = [item for item in history if _is_outgoing(item)]
    if link.url and demo is not None:
        since = link.published_at or as_utc(demo.updated_at)
        sent_after = any(to_utc(item.occurred_at) >= to_utc(since) for item in outgoing)
        if not sent_after and now - to_utc(since) <= timedelta(days=DEMO_FRESH_DAYS):
            out.reason = (f"Демо «{demo.title}» опубліковано {_day(since)} і ще не "
                          "надсилалося клієнту")
            return "demo_ready"
    if not outgoing and last_answer is None:
        out.reason = "Контактів із цим лідом ще не було: почни зі знайомства"
        return "intro"

    last_out = outgoing[0] if outgoing else None
    if last_answer is not None and (last_out is None
                                    or to_utc(last_answer.occurred_at)
                                    >= to_utc(last_out.occurred_at)):
        days = _days_since(last_answer.occurred_at, now)
        if last_answer.outcome == Outcome.CALLBACK and days >= FOLLOW_UP_DAYS:
            out.reason = (f"Клієнт просив зв'язатися пізніше ({_day(last_answer.occurred_at)},"
                          f" {days} дн. тому): час нагадати про себе")
            return "follow_up"
        out.reason = (f"Клієнт відповів {_day(last_answer.occurred_at)}: продовж розмову своїм "
                      "текстом (готовий шаблон не потрібен)")
        return None
    days = _days_since(last_out.occurred_at, now)
    if days >= FOLLOW_UP_DAYS:
        out.reason = (f"Остання спроба {_day(last_out.occurred_at)} ({days} дн. тому) "
                      "залишилася без відповіді")
        return "follow_up"
    wait = to_utc(last_out.occurred_at) + timedelta(days=FOLLOW_UP_DAYS)
    out.reason = (f"Остання спроба {_day(last_out.occurred_at)} — зачекай відповіді. "
                  f"Нагадування після паузи — з {_day(wait)}")
    return None
