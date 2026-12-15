"""Sequences and notifications (stage 11.4).

- A sequence is an ordered list of touches ("day 0: call", "in 2 days: Viber", ...). A lead
  enrolled in it gets the next step on its due date in "My day"; the person does the
  touch (nothing is sent automatically) and the step is marked done.
- A reply of the client, a CRM status from the stop list or "do not contact" stops the
  enrollment (hooks in the CRM services + a periodic reconcile for every other path).
- A lead has at most one open (ACTIVE / PAUSED) enrollment at a time.
- notifications is the feed of the in-app channel (the browser polls it). Other channels
  (Telegram, ...) implement NotificationChannel and are dispatched to after the row is
  stored; see app/services/notify/channels.py.
"""
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class EnrollmentStatus:
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    STOPPED = "STOPPED"
    ALL = (ACTIVE, PAUSED, COMPLETED, STOPPED)
    OPEN = (ACTIVE, PAUSED)
    LABELS = {ACTIVE: "Активна", PAUSED: "На паузі", COMPLETED: "Завершена",
              STOPPED: "Зупинена"}


class StopReason:
    REPLIED = "REPLIED"
    STATUS = "STATUS"
    DNC = "DNC"
    MANUAL = "MANUAL"
    DELETED = "DELETED"
    ALL = (REPLIED, STATUS, DNC, MANUAL, DELETED)
    LABELS = {REPLIED: "клієнт відповів", STATUS: "змінився статус",
              DNC: "не контактувати", MANUAL: "зупинено вручну", DELETED: "лід видалено"}


class NotificationKind:
    STEP = "STEP"
    REMINDER = "REMINDER"
    REPLY = "REPLY"
    CAMPAIGN = "CAMPAIGN"
    SYSTEM = "SYSTEM"
    ALL = (STEP, REMINDER, REPLY, CAMPAIGN, SYSTEM)
    LABELS = {STEP: "Крок послідовності", REMINDER: "Нагадування", REPLY: "Відповідь клієнта",
              CAMPAIGN: "Кампанія", SYSTEM: "Система"}


# Statuses that stop a new sequence by default (DO_NOT_CONTACT always stops).
DEFAULT_STOP_STATUSES = ["INTERESTED", "NEGOTIATION", "CLIENT", "REJECTED"]


class Sequence(TimestampMixin, Base):
    __tablename__ = "sequences"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    # NULL = for every niche (only a hint for choosing; any lead can be enrolled).
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    stop_on_reply: Mapped[bool] = mapped_column(Boolean, default=True)
    stop_statuses: Mapped[Any] = mapped_column(JSON, default=list)


class SequenceStep(TimestampMixin, Base):
    __tablename__ = "sequence_steps"
    __table_args__ = (UniqueConstraint("sequence_id", "position",
                                       name="uq_sequence_steps_sequence_id_position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sequence_id: Mapped[int] = mapped_column(ForeignKey("sequences.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    # Days after the previous step (the first step: after enrolling); 0 = right away.
    delay_days: Mapped[int] = mapped_column(Integer, default=0)
    channel: Mapped[str] = mapped_column(String(20))
    template_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("message_templates.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(200))


class SequenceEnrollment(TimestampMixin, Base):
    __tablename__ = "sequence_enrollments"
    __table_args__ = (
        Index("ix_sequence_enrollments_status_next_due_at", "status", "next_due_at"),
        Index("ix_sequence_enrollments_business_id_status", "business_id", "status"),
        Index("ix_sequence_enrollments_sequence_id_status", "sequence_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sequence_id: Mapped[int] = mapped_column(ForeignKey("sequences.id", ondelete="CASCADE"))
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(12), default=EnrollmentStatus.ACTIVE)
    # 0-based index of the next step to do (== number of steps passed).
    step_index: Mapped[int] = mapped_column(Integer, default=0)
    steps_done: Mapped[int] = mapped_column(Integer, default=0)
    next_due_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                            nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    paused_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                          nullable=True)
    last_done_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                             nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                            nullable=True)
    stop_reason: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_read_at_id", "read_at", "id"),
        Index("ix_notifications_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    business_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), nullable=True)
    # The same event never notifies twice ("step:12:1", "reminder:7:202611041000").
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True, unique=True)
    # Channels the notification was delivered to ("browser" = stored for the browser feed).
    channels: Mapped[str] = mapped_column(String(200), default="browser")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
