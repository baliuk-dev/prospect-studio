"""CRM (stage 7): interaction history, reminders (next actions) and the activity log.

The CRM status and priority live on businesses (crm_status, priority). They describe
the sales funnel only: the website status (website_status) is a separate thing and
is never changed by CRM actions.

Nothing here is denormalised onto businesses: the last interaction and the next
action are computed from interactions / reminders when they are read.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class CrmStatus:
    """Funnel stage of a lead (businesses.crm_status)."""

    NEW = "NEW"
    TO_CONTACT = "TO_CONTACT"
    CONTACTED = "CONTACTED"
    INTERESTED = "INTERESTED"
    NEGOTIATION = "NEGOTIATION"
    CLIENT = "CLIENT"
    REJECTED = "REJECTED"
    # The business asked not to be contacted: no bulk actions and no reminders.
    DO_NOT_CONTACT = "DO_NOT_CONTACT"

    ALL = (NEW, TO_CONTACT, CONTACTED, INTERESTED, NEGOTIATION, CLIENT, REJECTED,
           DO_NOT_CONTACT)
    # "In work": somebody is actively working with the lead.
    IN_WORK = (TO_CONTACT, CONTACTED, INTERESTED, NEGOTIATION)
    DEFAULT = NEW

    LABELS = {
        NEW: "Новий",
        TO_CONTACT: "До контакту",
        CONTACTED: "Зв'язалися",
        INTERESTED: "Зацікавлений",
        NEGOTIATION: "Переговори",
        CLIENT: "Клієнт",
        REJECTED: "Відхилено",
        DO_NOT_CONTACT: "Не контактувати",
    }


class Priority:
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    URGENT = "URGENT"

    ALL = (LOW, MEDIUM, HIGH, URGENT)
    DEFAULT = MEDIUM
    RANK = {LOW: 0, MEDIUM: 1, HIGH: 2, URGENT: 3}
    LABELS = {LOW: "Низький", MEDIUM: "Середній", HIGH: "Високий", URGENT: "Терміновий"}


class InteractionKind:
    CALL = "CALL"
    MESSAGE = "MESSAGE"
    CLIENT_REPLY = "CLIENT_REPLY"
    AGREEMENT = "AGREEMENT"
    MEETING = "MEETING"
    NEGOTIATION_RESULT = "NEGOTIATION_RESULT"
    NOTE = "NOTE"

    ALL = (CALL, MESSAGE, CLIENT_REPLY, AGREEMENT, MEETING, NEGOTIATION_RESULT, NOTE)
    LABELS = {
        CALL: "Телефонна розмова",
        MESSAGE: "Повідомлення",
        CLIENT_REPLY: "Відповідь клієнта",
        AGREEMENT: "Домовленість",
        MEETING: "Зустріч",
        NEGOTIATION_RESULT: "Результат переговорів",
        NOTE: "Нотатка",
    }


class Interaction(TimestampMixin, Base):
    """One entry of the work log with a lead: a call, a message, a note, ...

    occurred_at is when it happened (set by the user, defaults to now);
    created_at / updated_at are when the entry was written / last edited.
    """

    __tablename__ = "interactions"
    __table_args__ = (
        Index("ix_interactions_business_id_occurred_at", "business_id", "occurred_at"),
        Index("ix_interactions_occurred_at", "occurred_at"),  # stage 12.3 (0014): by day
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(30))
    text: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Stage 11.3 (migration 0010): how the contact happened — channel, direction, outcome.
# NULL for older records and whenever the person did not say. The columns belong to the
# table (Alembic sees them) but NOT to the mapped class: the ORM never selects or inserts
# them, so creating and reading interactions works on a database before 0010 too. They
# are read and written with Core statements by app/services/comms (only when the schema
# is ready).
Interaction.__table__.append_column(Column("channel", String(20), nullable=True))
Interaction.__table__.append_column(Column("direction", String(10), nullable=True))
Interaction.__table__.append_column(Column("outcome", String(30), nullable=True))
INTERACTIONS = Interaction.__table__


class Reminder(TimestampMixin, Base):
    """A planned next action with a lead. Open until it is marked done."""

    __tablename__ = "reminders"
    __table_args__ = (
        Index("ix_reminders_is_done_due_at", "is_done", "due_at"),
        Index("ix_reminders_business_id_is_done_due_at", "business_id", "is_done", "due_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    text: Mapped[str] = mapped_column(String(1000))
    is_done: Mapped[bool] = mapped_column(Boolean, default=False)
    done_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ActivityEntity:
    BUSINESS = "business"
    CONTACT = "contact"
    INTERACTION = "interaction"
    REMINDER = "reminder"
    DEMO = "demo"  # stage 9-10: demo sites (created / deleted / shared / exported)
    TAG = "tag"  # stage 11.1: a tag added to / removed from the lead
    SEQUENCE = "sequence"  # stage 11.4: enrolled / step done / paused / stopped
    DEAL = "deal"  # stage 11.5: a deal created / moved to another stage
    PROPOSAL = "proposal"  # stage 11.5: a commercial proposal created / status changed


class ActivityLog(Base):
    """Universal change history: who changed what, from which value to which, when.

    Rows are only added, never edited. business_id groups the history of one lead;
    entity_type / entity_id point at the changed row (it may be deleted later, the
    history stays).
    """

    __tablename__ = "activity_log"
    __table_args__ = (
        Index("ix_activity_log_business_id_created_at", "business_id", "created_at"),
        Index("ix_activity_log_created_at", "created_at"),
        Index("ix_activity_log_field", "field"),
        # stage 11.1: reports look up reminder rows closed by "do not contact" (QA audit)
        Index("ix_activity_log_entity_type_entity_id", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), nullable=True
    )
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    field: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    old_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actor: Mapped[str] = mapped_column(String(50), default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
