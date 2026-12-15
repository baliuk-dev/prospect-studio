"""Tags of leads and saved views of the lead list (stage 11.1).

A tag is a short user label ("Перезвонити восени", "Мережа"...). business_tags links
tags and leads; deleting a tag or a business removes only the links. A saved view is a
named query string of the lead list (filters + sort), validated against a whitelist of
known parameters when it is saved.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class Tag(TimestampMixin, Base):
    __tablename__ = "tags"
    __table_args__ = (Index("ix_tags_name_normalized", "name_normalized", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    name_normalized: Mapped[str] = mapped_column(String(40))
    color: Mapped[str] = mapped_column(String(20), default="gray")


class BusinessTag(Base):
    __tablename__ = "business_tags"
    __table_args__ = (Index("ix_business_tags_tag_id", "tag_id"),)

    business_id: Mapped[int] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(ForeignKey("tags.id", ondelete="CASCADE"),
                                        primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SavedView(TimestampMixin, Base):
    __tablename__ = "saved_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    query: Mapped[str] = mapped_column(String(2000), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    pinned: Mapped[bool] = mapped_column(Boolean, default=True)
