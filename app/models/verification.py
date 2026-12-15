"""Website verification: one row per check run plus the evidence that led to its result.

A check is never updated by a later check: a re-check adds a new row, so the full
history stays available. The business keeps only the latest summary
(businesses.website_status / website_confidence / website_checked_at).
"""
from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import utcnow

if TYPE_CHECKING:
    from app.models.business import Business


class WebsiteStatus:
    WEBSITE_FOUND = "WEBSITE_FOUND"
    WEBSITE_NOT_FOUND = "WEBSITE_NOT_FOUND"
    MANUAL_CONFIRMED_NO_WEBSITE = "MANUAL_CONFIRMED_NO_WEBSITE"
    UNCERTAIN = "UNCERTAIN"
    WEBSITE_BROKEN = "WEBSITE_BROKEN"

    ALL = (WEBSITE_FOUND, WEBSITE_NOT_FOUND, MANUAL_CONFIRMED_NO_WEBSITE, UNCERTAIN,
           WEBSITE_BROKEN)
    # Set by a person. Automatic checks are recorded, but never overwrite it.
    MANUAL = (MANUAL_CONFIRMED_NO_WEBSITE,)

    # Ukrainian labels for the UI and Excel (one source of truth).
    LABELS = {
        WEBSITE_FOUND: "Сайт знайдено",
        WEBSITE_NOT_FOUND: "Сайт не знайдено",
        MANUAL_CONFIRMED_NO_WEBSITE: "Без сайту (вручну)",
        UNCERTAIN: "Невизначено",
        WEBSITE_BROKEN: "Сайт не працює",
    }
    UNCHECKED_LABEL = "Не перевірено"


class CheckTrigger:
    AUTO = "AUTO"
    MANUAL = "MANUAL"
    RECHECK = "RECHECK"

    ALL = (AUTO, MANUAL, RECHECK)


class CheckStep:
    """Pipeline steps (ARCHITECTURE.md §5). Stored in website_check_evidence.step."""

    SOURCE_FIELDS = "SOURCE_FIELDS"
    SEARCH_NAME = "SEARCH_NAME"
    SEARCH_NAME_CITY = "SEARCH_NAME_CITY"
    SEARCH_PHONE = "SEARCH_PHONE"
    SEARCH_NAME_VARIANTS = "SEARCH_NAME_VARIANTS"
    DOMAIN_PROBE = "DOMAIN_PROBE"
    CLASSIFY = "CLASSIFY"
    AGGREGATE = "AGGREGATE"
    MANUAL = "MANUAL"

    ALL = (SOURCE_FIELDS, SEARCH_NAME, SEARCH_NAME_CITY, SEARCH_PHONE, SEARCH_NAME_VARIANTS,
           DOMAIN_PROBE, CLASSIFY, AGGREGATE, MANUAL)


class EvidenceClassification:
    OWN_SITE = "OWN_SITE"
    SOCIAL = "SOCIAL"
    DIRECTORY = "DIRECTORY"
    MAP = "MAP"
    OTHER = "OTHER"

    ALL = (OWN_SITE, SOCIAL, DIRECTORY, MAP, OTHER)


class WebsiteCheck(Base):
    __tablename__ = "website_checks"
    __table_args__ = (
        Index("ix_website_checks_business_id_started_at", "business_id", "started_at"),
        Index("ix_website_checks_status", "status"),
        Index("ix_website_checks_job_id", "job_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    job_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    triggered_by: Mapped[str] = mapped_column(String(20), default=CheckTrigger.AUTO)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # NULL while the check is still running (or was interrupted).
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # The URL the check considers the business's own website, if any.
    selected_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    found_urls: Mapped[Any] = mapped_column(JSON, nullable=True)
    checked_domains: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    business: Mapped["Business"] = relationship(back_populates="website_checks")
    evidence: Mapped[list["WebsiteCheckEvidence"]] = relationship(
        back_populates="check",
        order_by="WebsiteCheckEvidence.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def is_finished(self) -> bool:
        return self.finished_at is not None


class WebsiteCheckEvidence(Base):
    __tablename__ = "website_check_evidence"
    __table_args__ = (
        Index("ix_website_check_evidence_check_id", "check_id"),
        Index("ix_website_check_evidence_classification", "classification"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    check_id: Mapped[int] = mapped_column(ForeignKey("website_checks.id", ondelete="CASCADE"))
    step: Mapped[str] = mapped_column(String(40))
    source: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    query: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    url: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    final_url: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    http_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    redirect_chain: Mapped[Any] = mapped_column(JSON, nullable=True)
    classification: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    # Which business attributes were found on the page: {"name": true, "phone": false, ...}
    matches: Mapped[Any] = mapped_column(JSON, nullable=True)
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    check: Mapped["WebsiteCheck"] = relationship(back_populates="evidence")

