"""Message templates: CRUD, the variable values of a lead and compose (text + links).

DO_NOT_CONTACT blocks compose (409): no text and no links are given for such a lead.
"""
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationAppError
from app.models import Business, Category, MessageTemplate
from app.models.business import ContactType
from app.models.communications import Channel, TemplateChannel
from app.models.mixins import utcnow
from app.schemas.comms import (
    ComposeOut,
    MissingValue,
    TemplateCheck,
    TemplateCheckOut,
    TemplateIn,
    TemplateOut,
    TemplateUpdate,
)
from app.schemas.crm import ContactOut
from app.schemas.publishing import ClientLinkOut
from app.services.comms import links, variables
from app.services.comms.common import ensure_ready
from app.services.comms.profile import get_profile
from app.services.crm.common import get_lead
from app.services.crm.contacts import list_contacts
from app.services.crm.rules import ensure_contactable
from app.workers.timeutil import as_utc

MAX_TEMPLATES = 300


def _category_names(db: Session, ids) -> dict[int, str]:
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    return dict(db.execute(select(Category.id, Category.name_uk)
                           .where(Category.id.in_(ids))).all())


def template_out(row: MessageTemplate, names: Optional[dict[int, str]] = None) -> TemplateOut:
    names = names or {}
    return TemplateOut(
        id=row.id, name=row.name, channel=row.channel, category_id=row.category_id,
        category_name=names.get(row.category_id), subject=row.subject, body=row.body,
        is_active=row.is_active, position=row.position, usage_count=row.usage_count or 0,
        last_used_at=as_utc(row.last_used_at), variables=variables.used(row.subject, row.body),
        created_at=as_utc(row.created_at), updated_at=as_utc(row.updated_at))


def _outs(db: Session, rows) -> list[TemplateOut]:
    rows = list(rows)
    names = _category_names(db, [row.category_id for row in rows])
    return [template_out(row, names) for row in rows]


def get_template(db: Session, template_id: int) -> MessageTemplate:
    ensure_ready(db)
    row = db.get(MessageTemplate, template_id)
    if row is None:
        raise NotFoundError("Шаблон не знайдено")
    return row


def list_templates(db: Session, *, channel: Optional[str] = None,
                   category_id: Optional[int] = None, active_only: bool = False
                   ) -> list[TemplateOut]:
    ensure_ready(db)
    statement = select(MessageTemplate)
    if channel:
        allowed = [channel]
        if channel in Channel.WRITTEN:
            allowed.append(TemplateChannel.ANY)
        statement = statement.where(MessageTemplate.channel.in_(allowed))
    if category_id is not None:
        statement = statement.where((MessageTemplate.category_id == category_id)
                                    | MessageTemplate.category_id.is_(None))
    if active_only:
        statement = statement.where(MessageTemplate.is_active.is_(True))
    # Niche templates first, then the order the person set.
    statement = statement.order_by(MessageTemplate.category_id.is_(None),
                                   MessageTemplate.position, MessageTemplate.id)
    return _outs(db, db.scalars(statement))


def _check(db: Session, subject: Optional[str], body: str, category_id: Optional[int],
           channel: str) -> None:
    problems = variables.errors(subject, body)
    if problems:
        raise ValidationAppError(problems[0], details={"errors": problems})
    if subject and channel != Channel.EMAIL:
        raise ValidationAppError("Тема буває лише в шаблона для e-mail")
    if category_id is not None and db.get(Category, category_id) is None:
        raise ValidationAppError("Категорію не знайдено")


def create_template(db: Session, data: TemplateIn) -> TemplateOut:
    ensure_ready(db)
    if (db.scalar(select(func.count(MessageTemplate.id))) or 0) >= MAX_TEMPLATES:
        raise ValidationAppError(f"Можна мати до {MAX_TEMPLATES} шаблонів")
    _check(db, data.subject, data.body, data.category_id, data.channel)
    position = (db.scalar(select(func.max(MessageTemplate.position))) or 0) + 1
    row = MessageTemplate(name=data.name, channel=data.channel, category_id=data.category_id,
                          subject=data.subject, body=data.body, is_active=data.is_active,
                          position=position, usage_count=0)
    db.add(row)
    db.commit()
    return _outs(db, [row])[0]


def update_template(db: Session, template_id: int, data: TemplateUpdate) -> TemplateOut:
    row = get_template(db, template_id)
    sent = data.model_fields_set
    channel = data.channel or row.channel
    subject = data.subject if "subject" in sent else row.subject
    body = data.body if data.body is not None else row.body
    category_id = data.category_id if "category_id" in sent else row.category_id
    if channel != Channel.EMAIL and "subject" not in sent:
        subject = None  # the channel changed away from e-mail: the subject goes
    _check(db, subject, body, category_id, channel)
    row.channel, row.subject, row.body, row.category_id = channel, subject, body, category_id
    if data.name is not None:
        row.name = data.name
    if data.is_active is not None:
        row.is_active = data.is_active
    if data.position is not None:
        row.position = data.position
    row.updated_at = utcnow()
    db.commit()
    return _outs(db, [row])[0]


def delete_template(db: Session, template_id: int) -> None:
    row = get_template(db, template_id)
    db.delete(row)
    db.commit()


def mark_used(db: Session, template_id: int) -> None:
    row = db.get(MessageTemplate, template_id)
    if row is not None:
        row.usage_count = (row.usage_count or 0) + 1
        row.last_used_at = utcnow()


# ---------- values of a lead ----------

def _primary(contacts: list[ContactOut], kind: str) -> Optional[str]:
    of_kind = [c for c in contacts if c.type == kind]
    of_kind.sort(key=lambda c: (not c.is_primary, c.id))
    return of_kind[0].value if of_kind else None


def client_link(db: Session, business_id: int, settings: Settings,
                origin: Optional[str]) -> ClientLinkOut:
    """The one link for the client (stage 12.1): the published page, else PUBLIC_BASE_URL."""
    from app.services.publishing.client_link import for_business

    return for_business(db, settings, business_id, origin)


def demo_link(db: Session, business_id: int, settings: Settings,
              origin: Optional[str]) -> Optional[str]:
    return client_link(db, business_id, settings, origin).url


def demo_client_link(db: Session, business_id: int, demo_id: int, settings: Settings,
                     origin: Optional[str]) -> ClientLinkOut:
    """The client link of one demo of the lead (stage 12.2: «Надіслати клієнту»)."""
    from app.models import DemoSite
    from app.services.demo_studio.ownership import demo_tables_ready
    from app.services.publishing.client_link import for_demo

    demo = db.get(DemoSite, demo_id) if demo_tables_ready(db) else None
    if demo is None or demo.business_id != business_id:
        raise ValidationAppError("Це демо не належить цьому ліду")
    return for_demo(db, settings, demo, origin)


def lead_context(db: Session, business: Business, contacts: list[ContactOut],
                 settings: Settings, origin: Optional[str], demo_id: Optional[int] = None
                 ) -> tuple[dict[str, Optional[str]], dict[str, str], ClientLinkOut]:
    """(values, hints of the missing values that depend on the lead, client link)."""
    category = db.get(Category, business.category_id) if business.category_id else None
    link = client_link(db, business.id, settings, origin) if demo_id is None \
        else demo_client_link(db, business.id, demo_id, settings, origin)
    values: dict[str, Optional[str]] = {
        "name": business.name,
        "category": category.name_uk if category else None,
        "city": business.city_name,
        "address": business.address,
        "website": business.website_url,
        "phone": _primary(contacts, ContactType.PHONE),
        "email": _primary(contacts, ContactType.EMAIL),
        "demo_link": link.url,
    }
    values.update(variables.profile_values(get_profile(db)))
    values = {key: (value.strip() if isinstance(value, str) else value) or None
              for key, value in values.items()}
    hints = {"demo_link": link.hint} if link.url is None and link.hint else {}
    return values, hints, link


def lead_values(db: Session, business: Business, contacts: list[ContactOut],
                settings: Settings, origin: Optional[str]) -> dict[str, Optional[str]]:
    return lead_context(db, business, contacts, settings, origin)[0]


def _merge_missing(*lists: list[MissingValue]) -> list[MissingValue]:
    result: list[MissingValue] = []
    for items in lists:
        for item in items:
            if all(other.key != item.key for other in result):
                result.append(item)
    return result


def check(db: Session, data: TemplateCheck, settings: Settings,
          origin: Optional[str]) -> TemplateCheckOut:
    """Validate a text (unknown variables, braces) and show it on a lead or sample data."""
    problems = variables.errors(data.subject, data.body)
    sample = data.business_id is None
    hints: dict[str, str] = {}
    link = None
    used = variables.used(data.subject, data.body)
    if sample:
        values = variables.sample_values()
        values.update({k: v for k, v in variables.profile_values(get_profile(db)).items()
                       if v})
    else:
        business = get_lead(db, data.business_id)
        values, hints, link = lead_context(db, business, list_contacts(db, business.id),
                                           settings, origin)
    _, preview, missing_body = variables.render(data.body, values, hints)
    subject_preview, missing_subject = None, []
    if data.subject:
        _, subject_preview, missing_subject = variables.render(data.subject, values, hints)
    return TemplateCheckOut(
        valid=not problems, errors=problems, variables=used,
        preview=preview, subject_preview=subject_preview,
        missing=_merge_missing(missing_subject, missing_body), sample=sample,
        client_link=link if "demo_link" in used else None)


def render_for_lead(db: Session, template: MessageTemplate, business: Business,
                    contacts: list[ContactOut], settings: Settings, origin: Optional[str]
                    ) -> tuple[Optional[str], Optional[str], str, list[MissingValue]]:
    """(text, subject, preview, missing); text / subject are None when a value is missing."""
    text, subject, preview, missing, _ = render_with_link(db, template, business, contacts,
                                                          settings, origin)
    return text, subject, preview, missing


def render_with_link(db: Session, template: MessageTemplate, business: Business,
                     contacts: list[ContactOut], settings: Settings, origin: Optional[str],
                     demo_id: Optional[int] = None
                     ) -> tuple[Optional[str], Optional[str], str, list[MissingValue],
                                Optional[ClientLinkOut]]:
    """render_for_lead + the client link when the template uses {{demo_link}}."""
    values, hints, link = lead_context(db, business, contacts, settings, origin, demo_id)
    text, preview, missing_body = variables.render(template.body, values, hints)
    subject, missing_subject = None, []
    if template.subject:
        subject, _, missing_subject = variables.render(template.subject, values, hints)
    missing = _merge_missing(missing_subject, missing_body)
    if "demo_link" not in variables.used(template.subject, template.body):
        link = None
    if missing:
        return None, None, preview, missing, link
    return text, subject, preview, missing, link


def compose(db: Session, business_id: int, settings: Settings, origin: Optional[str], *,
            template_id: Optional[int] = None, channel: Optional[str] = None,
            demo_id: Optional[int] = None) -> ComposeOut:
    """The text of a template for a lead and the links that open it (nothing is sent)."""
    ensure_ready(db)
    business = get_lead(db, business_id)
    ensure_contactable(business)
    if channel is not None and channel not in Channel.ALL:
        raise ValidationAppError("Невідомий канал")
    if demo_id is not None and template_id is None:
        demo_client_link(db, business.id, demo_id, settings, origin)  # the demo is the lead's
    contacts = list_contacts(db, business.id)
    channels = links.available(contacts)
    out = ComposeOut(business_id=business.id, channel=channel, ready=True, channels=channels)
    out.templates = list_templates(db, channel=channel, category_id=business.category_id,
                                   active_only=True) if channel else []
    text = subject = None
    if template_id is not None:
        template = get_template(db, template_id)
        if channel and template.channel not in (channel, TemplateChannel.ANY):
            raise ValidationAppError("Цей шаблон для іншого каналу")
        if template.channel == TemplateChannel.ANY and channel == Channel.PHONE:
            raise ValidationAppError("Для дзвінка обери скрипт дзвінка")
        text, subject, preview, missing, link = render_with_link(
            db, template, business, contacts, settings, origin, demo_id)
        out.client_link = link
        out.template_id, out.template_name = template.id, template.name
        out.preview, out.missing = preview, missing
        out.ready = not missing
        out.text, out.subject = text, subject
        if not out.ready:
            return out  # no links until every value is there
    send_text = text if channel != Channel.PHONE else None
    out.links = links.links_for(contacts, channel, send_text, subject)
    return out
