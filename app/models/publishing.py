"""Public demos (stage 11.6): what is published on the separate public server, and the
client feedback that came back from it.

- demo_publications: one row per demo site. The demo is exported as a static site into
  PUBLIC_SITE_DIR/sites/{token}/ (token = 32 random bytes, unrelated to the stage 10 link)
  and served by the public server (app/public_server), which never opens this database.
  Unpublishing removes the folder; publishing again makes a new token (an old link never
  comes back). views_count / last_viewed_at are imported from the public server.
- demo_feedback: a reaction with an optional comment left on a published page. It is
  imported from the public server's own small database and waits for review: only an
  accepted feedback becomes an inbound interaction of the lead (interaction_id).
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class PublicationStatus:
    PUBLISHED = "PUBLISHED"
    UNPUBLISHED = "UNPUBLISHED"
    ALL = (PUBLISHED, UNPUBLISHED)
    LABELS = {PUBLISHED: "Опубліковано", UNPUBLISHED: "Знято з публікації"}


class FeedbackReaction:
    LIKE = "LIKE"
    CHANGES = "CHANGES"
    NO = "NO"
    ALL = (LIKE, CHANGES, NO)
    LABELS = {LIKE: "Подобається", CHANGES: "Є побажання", NO: "Не цікаво"}


class FeedbackStatus:
    NEW = "NEW"
    ACCEPTED = "ACCEPTED"
    SPAM = "SPAM"
    ALL = (NEW, ACCEPTED, SPAM)
    LABELS = {NEW: "Нові", ACCEPTED: "Прийняті", SPAM: "Спам"}


class DemoPublication(TimestampMixin, Base):
    __tablename__ = "demo_publications"
    __table_args__ = (
        Index("ix_demo_publications_demo_site_id", "demo_site_id", unique=True),
        Index("ix_demo_publications_token", "token", unique=True),
        Index("ix_demo_publications_business_id", "business_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    demo_site_id: Mapped[int] = mapped_column(
        ForeignKey("demo_sites.id", ondelete="CASCADE"))
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    token: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default=PublicationStatus.PUBLISHED)
    feedback_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # demo_sites.revision that was exported (older than the demo = "the page is outdated").
    demo_revision: Mapped[int] = mapped_column(Integer, default=1)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    unpublished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                               nullable=True)
    views_count: Mapped[int] = mapped_column(Integer, default=0)
    last_viewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                               nullable=True)


class DemoFeedback(Base):
    __tablename__ = "demo_feedback"
    __table_args__ = (
        Index("ix_demo_feedback_remote_uid", "remote_uid", unique=True),
        Index("ix_demo_feedback_status_id", "status", "id"),
        Index("ix_demo_feedback_business_id", "business_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    remote_uid: Mapped[str] = mapped_column(String(64))
    publication_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("demo_publications.id", ondelete="SET NULL"), nullable=True)
    demo_site_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("demo_sites.id", ondelete="SET NULL"), nullable=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    reaction: Mapped[str] = mapped_column(String(20))
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    contact: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default=FeedbackStatus.NEW)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                            nullable=True)
    interaction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("interactions.id", ondelete="SET NULL"), nullable=True)
