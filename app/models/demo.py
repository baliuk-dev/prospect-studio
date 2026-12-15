"""Demo Studio (stage 9): demo sites of a business, spec snapshots and uploaded images.

A demo site is a validated JSON specification (site_spec, see
app/services/demo_studio/spec.py) plus metadata. The current working state lives in
demo_sites.site_spec; demo_versions keeps full snapshots: version 1 = the spec as it was
generated, then one version per save that changed the content (stage 10), restores
included. The client link (stage 10) is a random token in public_slug, active while
is_public is true. A demo never changes its business: it keeps its own copy of the
business data.
"""
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class DemoStatus:
    DRAFT = "DRAFT"

    ALL = (DRAFT,)
    LABELS = {DRAFT: "Чернетка"}


class DemoSite(TimestampMixin, Base):
    __tablename__ = "demo_sites"
    __table_args__ = (
        Index("ix_demo_sites_business_id", "business_id"),
        Index("ix_demo_sites_updated_at", "updated_at"),
        Index("ix_demo_sites_public_slug", "public_slug", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    design_system: Mapped[str] = mapped_column(String(40))
    category_template: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(
        String(20), default=DemoStatus.DRAFT, server_default=text("'DRAFT'")
    )
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    site_spec: Mapped[Any] = mapped_column(JSON)
    # Incremented by every save: a save based on an older revision gets 409.
    revision: Mapped[int] = mapped_column(Integer, default=1)
    # Client link (stage 10): a random token for /p/{public_slug}; the link works only
    # while is_public is true. Disabling clears the token, so an old link never returns.
    public_slug: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    is_public: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("0")
    )
    public_created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    public_disabled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class VersionKind:
    GENERATED = "generated"     # version 1 of a generated demo
    DUPLICATE = "duplicate"     # version 1 of a copy
    INITIAL = "initial"         # snapshot of a stage 9 demo made by migration 0007
    SAVE = "save"
    RESTORE = "restore"

    ALL = (GENERATED, DUPLICATE, INITIAL, SAVE, RESTORE)
    LABELS = {GENERATED: "Генерація", DUPLICATE: "Копія", INITIAL: "Початкова версія",
              SAVE: "Збереження", RESTORE: "Відновлення"}


class DemoVersion(Base):
    """A full snapshot of site_spec. version_no grows and is never reused (old versions
    beyond DEMO_MAX_VERSIONS are removed, the numbers of the others stay)."""

    __tablename__ = "demo_versions"
    __table_args__ = (
        Index("ix_demo_versions_demo_site_id_version_no", "demo_site_id", "version_no",
              unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    demo_site_id: Mapped[int] = mapped_column(
        ForeignKey("demo_sites.id", ondelete="CASCADE")
    )
    version_no: Mapped[int] = mapped_column(Integer)
    site_spec: Mapped[Any] = mapped_column(JSON)
    note: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(
        String(20), default=VersionKind.SAVE, server_default=text("'save'")
    )
    # sha256 of the spec (without business.id): saving unchanged content adds no version.
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # demo_sites.revision right after this version was written.
    revision: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    restored_from: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class DemoAsset(Base):
    """An uploaded image. The file is storage/uploads/{demo_site_id}/{filename_stored};
    the original name is kept only as a label and is never part of a path.
    deleted_at (stage 10): removed from the demo's photos but still needed by a saved
    version, so the file stays until no version refers to it."""

    __tablename__ = "demo_assets"
    __table_args__ = (
        Index("ix_demo_assets_demo_site_id", "demo_site_id"),
        Index("ix_demo_assets_filename_stored", "filename_stored", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    demo_site_id: Mapped[int] = mapped_column(
        ForeignKey("demo_sites.id", ondelete="CASCADE")
    )
    filename_stored: Mapped[str] = mapped_column(String(80))
    original_name: Mapped[str] = mapped_column(String(255))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(Integer)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True),
                                                           nullable=True)
