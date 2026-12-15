"""Communications (stage 11.3): message templates, the sales argument library and the
labels of the new interaction fields (channel, direction, outcome).

- A template is text with {{variables}} taken only from the lead card and the user's
  profile. A variable without a value makes the render fail (it is never guessed).
- Nothing is ever sent automatically: the app builds a deep link (tel:, viber://,
  https://wa.me/, https://t.me/, https://ig.me/, mailto:) and the person presses "send"
  in their own app.
- An argument is a selling point or an answer to an objection, either for one niche
  (category) or for all of them (category_id NULL).
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin


class Channel:
    """How the contact happened (interactions.channel, message_templates.channel)."""

    PHONE = "PHONE"
    SMS = "SMS"
    VIBER = "VIBER"
    TELEGRAM = "TELEGRAM"
    WHATSAPP = "WHATSAPP"
    INSTAGRAM = "INSTAGRAM"
    FACEBOOK = "FACEBOOK"
    EMAIL = "EMAIL"
    IN_PERSON = "IN_PERSON"
    OTHER = "OTHER"

    ALL = (PHONE, SMS, VIBER, TELEGRAM, WHATSAPP, INSTAGRAM, FACEBOOK, EMAIL, IN_PERSON,
           OTHER)
    # Written channels: a template text can be opened / copied for them.
    WRITTEN = (SMS, VIBER, TELEGRAM, WHATSAPP, INSTAGRAM, FACEBOOK, EMAIL)
    LABELS = {
        PHONE: "Телефон",
        SMS: "SMS",
        VIBER: "Viber",
        TELEGRAM: "Telegram",
        WHATSAPP: "WhatsApp",
        INSTAGRAM: "Instagram",
        FACEBOOK: "Facebook",
        EMAIL: "E-mail",
        IN_PERSON: "Особисто",
        OTHER: "Інше",
    }


class TemplateChannel:
    """message_templates.channel: ANY = every written channel; PHONE = a call script."""

    ANY = "ANY"
    ALL = (ANY, Channel.PHONE, *Channel.WRITTEN)
    LABELS = {ANY: "Будь-який письмовий канал", Channel.PHONE: "Скрипт дзвінка",
              **{key: Channel.LABELS[key] for key in Channel.WRITTEN}}


class Direction:
    OUTBOUND = "OUTBOUND"
    INBOUND = "INBOUND"
    ALL = (OUTBOUND, INBOUND)
    LABELS = {OUTBOUND: "Вихідний", INBOUND: "Вхідний"}


class Outcome:
    NO_ANSWER = "NO_ANSWER"
    CALLBACK = "CALLBACK"
    SENT = "SENT"
    REPLIED = "REPLIED"
    INTERESTED = "INTERESTED"
    NOT_INTERESTED = "NOT_INTERESTED"
    MEETING = "MEETING"
    WRONG_CONTACT = "WRONG_CONTACT"
    DO_NOT_CONTACT = "DO_NOT_CONTACT"

    ALL = (NO_ANSWER, CALLBACK, SENT, REPLIED, INTERESTED, NOT_INTERESTED, MEETING,
           WRONG_CONTACT, DO_NOT_CONTACT)
    LABELS = {
        NO_ANSWER: "Не відповіли",
        CALLBACK: "Просили зв'язатися пізніше",
        SENT: "Надіслано",
        REPLIED: "Відповіли",
        INTERESTED: "Цікаво",
        NOT_INTERESTED: "Не цікаво",
        MEETING: "Домовились про зустріч",
        WRONG_CONTACT: "Неправильний контакт",
        DO_NOT_CONTACT: "Просять не контактувати",
    }
    # The lead answered (stops sequences in stage 11.4, counts as a reply).
    RESPONSES = (REPLIED, INTERESTED, NOT_INTERESTED, MEETING, CALLBACK, DO_NOT_CONTACT)


class ArgumentKind:
    ARGUMENT = "ARGUMENT"
    OBJECTION = "OBJECTION"
    ALL = (ARGUMENT, OBJECTION)
    LABELS = {ARGUMENT: "Аргумент", OBJECTION: "Заперечення"}


class MessageTemplate(TimestampMixin, Base):
    __tablename__ = "message_templates"
    __table_args__ = (Index("ix_message_templates_channel", "channel"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    channel: Mapped[str] = mapped_column(String(20), default=TemplateChannel.ANY)
    # NULL = for every niche.
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    subject: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    usage_count: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                             nullable=True)


class SalesArgument(TimestampMixin, Base):
    __tablename__ = "sales_arguments"
    __table_args__ = (Index("ix_sales_arguments_category_id_kind", "category_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default=ArgumentKind.ARGUMENT)
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), nullable=True)
    # ARGUMENT: the point; OBJECTION: what the client says.
    title: Mapped[str] = mapped_column(String(200))
    # ARGUMENT: how to say it; OBJECTION: the answer.
    body: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
