"""Businesses found by discovery, their sources, contacts and duplicate candidates."""
from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow

if TYPE_CHECKING:
    from app.models.verification import WebsiteCheck


class ContactType:
    PHONE = "PHONE"
    EMAIL = "EMAIL"
    INSTAGRAM = "INSTAGRAM"
    FACEBOOK = "FACEBOOK"
    TELEGRAM = "TELEGRAM"
    TIKTOK = "TIKTOK"
    OTHER = "OTHER"

    ALL = (PHONE, EMAIL, INSTAGRAM, FACEBOOK, TELEGRAM, TIKTOK, OTHER)
    # Which type is the business's main contact when several types exist.
    MAIN_ORDER = (PHONE, EMAIL, INSTAGRAM, TELEGRAM, FACEBOOK, TIKTOK, OTHER)


class ContactVerification:
    """contacts.verification_status. NULL = not verified by a person."""

    VERIFIED = "VERIFIED"


class ContactSource:
    """contacts.source values. Discovery adapters store their own name (e.g. "osm")."""

    MANUAL = "manual"
    OSM = "osm"
    WEBSITE = "website"

    # Lower rank wins when a primary contact is chosen. An OSM value belongs to the
    # specific place (branch); a website may list a chain's central number.
    RANK = {MANUAL: 0, OSM: 1, WEBSITE: 3}
    DEFAULT_RANK = 2


class DuplicateStatus:
    PENDING = "PENDING"
    MERGED = "MERGED"
    REJECTED = "REJECTED"


class Business(TimestampMixin, Base):
    __tablename__ = "businesses"
    __table_args__ = (
        Index("ix_businesses_name_normalized", "name_normalized"),
        Index("ix_businesses_geo_place_id_category_id", "geo_place_id", "category_id"),
        Index("ix_businesses_is_deleted", "is_deleted"),
        Index("ix_businesses_website_status", "website_status"),
        Index("ix_businesses_crm_status_priority", "crm_status", "priority"),
        Index("ix_businesses_priority", "priority"),
        Index("ix_businesses_updated_at", "updated_at"),  # stage 12.3 (0014): default order
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    name_normalized: Mapped[str] = mapped_column(String(255))
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), nullable=True
    )
    geo_place_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("geo_places.id", ondelete="SET NULL"), nullable=True
    )
    region_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    city_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lon: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Website as published by the source. Verification (stage 6) decides what it means.
    website_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    # Latest verification summary (stage 6). NULL = not checked yet.
    # The full history lives in website_checks.
    website_status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    website_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    website_checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # CRM (stage 7): funnel stage and priority (app.models.crm.CrmStatus / Priority).
    # Independent of website_status: CRM actions never change the website status.
    crm_status: Mapped[str] = mapped_column(
        String(30), default="NEW", server_default=text("'NEW'"), nullable=False
    )
    priority: Mapped[str] = mapped_column(
        String(20), default="MEDIUM", server_default=text("'MEDIUM'"), nullable=False
    )
    merged_into_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("businesses.id", ondelete="SET NULL"), nullable=True
    )
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)

    sources: Mapped[list["BusinessSource"]] = relationship(
        back_populates="business", order_by="BusinessSource.id"
    )
    contacts: Mapped[list["Contact"]] = relationship(
        back_populates="business", order_by="Contact.id"
    )
    website_checks: Mapped[list["WebsiteCheck"]] = relationship(
        back_populates="business", order_by="WebsiteCheck.id", passive_deletes=True
    )


class BusinessSource(Base):
    __tablename__ = "business_sources"
    __table_args__ = (
        Index("ix_business_sources_source_source_id", "source", "source_id", unique=True),
        Index("ix_business_sources_business_id", "business_id"),
        Index("ix_business_sources_job_id", "job_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(30))
    source_id: Mapped[str] = mapped_column(String(100))
    source_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    raw: Mapped[Any] = mapped_column(JSON, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    job_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )

    business: Mapped["Business"] = relationship(back_populates="sources")


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (
        Index("ix_contacts_type_value_normalized", "type", "value_normalized"),
        Index(
            "ix_contacts_business_id_type_value",
            "business_id", "type", "value_normalized",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(20))
    value_raw: Mapped[str] = mapped_column(String(500))
    value_normalized: Mapped[str] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(String(30))
    source_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    obtained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    verification_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    # Soft delete (stage 7): a deleted contact keeps its row, so contact collection
    # does not add the same value again. Every reader filters deleted_at IS NULL.
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    business: Mapped["Business"] = relationship(back_populates="contacts")


class DuplicateCandidate(Base):
    """A pair that may be the same business. business_a_id < business_b_id."""

    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        Index("ix_duplicate_candidates_pair", "business_a_id", "business_b_id", unique=True),
        Index("ix_duplicate_candidates_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_a_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    business_b_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    score: Mapped[float] = mapped_column(Float)
    reasons: Mapped[Any] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=DuplicateStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

