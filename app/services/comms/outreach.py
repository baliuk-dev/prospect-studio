"""One-click outreach log: "I called / wrote — this is what happened".

One request records the interaction with its channel, direction and outcome, and — only
when the person chose so — changes the CRM status and plans the next action:
- an OUTBOUND contact with a "do not contact" lead is refused (409 do_not_contact);
- the outcome "asked not to be contacted" always sets DO_NOT_CONTACT (that closes the
  open reminders, as everywhere in the CRM);
- with a template and no own text the template is rendered again on the server: a
  variable without a value is an error (422 template_missing_values), nothing is guessed;
- nothing is sent anywhere: the record describes what the person did in their own app.
"""
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ConflictError, ValidationAppError
from app.models.business import ContactType
from app.models.communications import Channel, Direction, Outcome, TemplateChannel
from app.models.crm import CrmStatus, InteractionKind
from app.schemas.comms import OutreachCreate, OutreachOut
from app.schemas.crm import InteractionCreate, ReminderCreate
from app.services.comms import links
from app.services.comms.common import ensure_ready
from app.services.comms.templates import get_template, mark_used, render_for_lead
from app.services.crm import interactions, reminders
from app.services.crm.common import get_lead
from app.services.crm.contacts import list_contacts
from app.services.crm.leads import _apply_status, _conflict
from app.services.crm.rules import ensure_contactable

# Where a lead usually moves after an outcome (a suggestion for the UI: the status
# changes only when the request asks for it). Only forward moves are suggested.
FUNNEL = (CrmStatus.NEW, CrmStatus.TO_CONTACT, CrmStatus.CONTACTED, CrmStatus.INTERESTED,
          CrmStatus.NEGOTIATION, CrmStatus.CLIENT)
SUGGEST = {
    Outcome.NO_ANSWER: CrmStatus.CONTACTED,
    Outcome.CALLBACK: CrmStatus.CONTACTED,
    Outcome.SENT: CrmStatus.CONTACTED,
    Outcome.REPLIED: CrmStatus.CONTACTED,
    Outcome.INTERESTED: CrmStatus.INTERESTED,
    Outcome.MEETING: CrmStatus.NEGOTIATION,
    Outcome.NOT_INTERESTED: CrmStatus.REJECTED,
    Outcome.DO_NOT_CONTACT: CrmStatus.DO_NOT_CONTACT,
}
INBOUND_OUTCOMES = (Outcome.REPLIED, Outcome.INTERESTED, Outcome.NOT_INTERESTED,
                    Outcome.MEETING, Outcome.CALLBACK, Outcome.DO_NOT_CONTACT)


def suggested_status(current: str, outcome: str) -> Optional[str]:
    target = SUGGEST.get(outcome)
    if target is None or target == current:
        return None
    if target in (CrmStatus.DO_NOT_CONTACT, CrmStatus.REJECTED):
        return target if current not in (CrmStatus.CLIENT, CrmStatus.DO_NOT_CONTACT) else None
    if current in FUNNEL and FUNNEL.index(target) > FUNNEL.index(current):
        return target
    return None


def kind_for(channel: str, direction: str) -> str:
    if channel == Channel.PHONE:
        return InteractionKind.CALL
    if channel == Channel.IN_PERSON:
        return InteractionKind.MEETING
    return InteractionKind.CLIENT_REPLY if direction == Direction.INBOUND \
        else InteractionKind.MESSAGE


def _contact_label(contact) -> str:
    if contact.type == ContactType.PHONE:
        return links._phone_label(contact.value)
    return contact.value


def log_outreach(db: Session, business_id: int, data: OutreachCreate, settings: Settings,
                 origin: Optional[str]) -> OutreachOut:
    ensure_ready(db)
    business = get_lead(db, business_id)
    db.refresh(business)
    if data.direction == Direction.OUTBOUND:
        ensure_contactable(business)
        if data.outcome == Outcome.REPLIED:
            raise ValidationAppError("«Відповіли» — це вхідна відповідь: обери напрям «Вхідний»")
    elif data.outcome not in INBOUND_OUTCOMES:
        raise ValidationAppError("Для вхідної відповіді обери, що відповів клієнт")
    if data.expected_crm_status and data.expected_crm_status != business.crm_status:
        raise _conflict("Статус", CrmStatus.LABELS.get(business.crm_status,
                                                        business.crm_status))
    contacts = list_contacts(db, business.id)
    contact = None
    if data.contact_id is not None:
        contact = next((c for c in contacts if c.id == data.contact_id), None)
        if contact is None:
            raise ValidationAppError("Контакт не знайдено в цьому ліді")

    if data.close_reminder_ids:
        reminders.check_for_lead(db, business.id, data.close_reminder_ids)

    message = data.text
    template = None
    if data.template_id is not None:
        template = get_template(db, data.template_id)
        if template.channel not in (data.channel, TemplateChannel.ANY):
            raise ValidationAppError("Цей шаблон для іншого каналу")
        if message is None:
            text, _, _, missing = render_for_lead(db, template, business, contacts, settings,
                                                  origin)
            if missing:
                raise ValidationAppError(
                    "Шаблон не можна використати: немає даних — "
                    + ", ".join(item.label for item in missing),
                    code="template_missing_values",
                    details={"missing": [item.model_dump() for item in missing]})
            message = text

    head = Channel.LABELS[data.channel]
    if contact is not None:
        head += f" · {_contact_label(contact)}"
    head += f": {Outcome.LABELS[data.outcome].lower()}"
    if template is not None:
        head += f" (шаблон «{template.name}»)"
    body = f"{head}\n\n{message}" if message else head

    created = interactions.add_interaction(db, business.id, InteractionCreate(
        kind=kind_for(data.channel, data.direction), text=body[:5000],
        occurred_at=data.occurred_at, channel=data.channel, direction=data.direction,
        outcome=data.outcome), commit=False)
    closed = reminders.close_for_lead(db, business.id, data.close_reminder_ids)

    target = data.crm_status
    if data.outcome == Outcome.DO_NOT_CONTACT:
        target = CrmStatus.DO_NOT_CONTACT
    changed = False
    if target and target != business.crm_status:
        result = _apply_status(db, business.id, business.crm_status, target)
        if result is False:
            db.rollback()
            raise _conflict("Статус", "інший")
        changed = bool(result)
    final_status = target if changed else business.crm_status

    reminder, reused = None, False
    if data.reminder_due_at is not None:
        if final_status == CrmStatus.DO_NOT_CONTACT:
            db.rollback()
            raise ConflictError("Бізнес просив не контактувати: нагадування не плануються",
                                code="do_not_contact")
        db.expire(business)
        reminder_text = data.reminder_text \
            or f"Зв'язатися ще раз ({Channel.LABELS[data.channel]})"
        same = reminders.open_same_day(db, [business.id], data.reminder_due_at, reminder_text,
                                       tz_offset=data.tz_offset).get(business.id)
        if same is not None:  # the same next step is already planned for that day
            reminder, reused = reminders.reminder_out(same), True
        else:
            reminder = reminders.add_reminder(db, business.id, ReminderCreate(
                due_at=data.reminder_due_at, text=reminder_text), commit=False)
    if template is not None:
        mark_used(db, template.id)
    db.commit()
    return OutreachOut(interaction=created, crm_status=final_status, status_changed=changed,
                       reminder=reminder, reminder_reused=reused, closed_reminders=closed)
