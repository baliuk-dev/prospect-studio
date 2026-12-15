"""KATOTTG geography: places hierarchy and import history."""
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, utcnow


class GeoImport(Base):
    __tablename__ = "geo_imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    label: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rows_read: Mapped[int] = mapped_column(Integer, default=0)
    places_in_file: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    unchanged_count: Mapped[int] = mapped_column(Integer, default=0)
    deactivated_count: Mapped[int] = mapped_column(Integer, default=0)
    reactivated_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)


class GeoPlace(TimestampMixin, Base):
    """One KATOTTG object. level: 1 oblast/special city, 2 raion, 3 hromada,
    4 settlement, 5 city district.

    lat / lon / osm_ref are filled by discovery (stage 5) when the place is matched
    to an OpenStreetMap object: osm_ref is "relation:ID", "way:ID" or "node:ID".
    """

    __tablename__ = "geo_places"
    __table_args__ = (
        Index("ix_geo_places_katottg_code", "katottg_code", unique=True),
        Index("ix_geo_places_name_search", "name_search"),
        Index("ix_geo_places_region_id_level", "region_id", "level"),
        Index("ix_geo_places_parent_id", "parent_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    katottg_code: Mapped[str] = mapped_column(String(19))
    level: Mapped[int] = mapped_column(Integer)
    category: Mapped[Optional[str]] = mapped_column(String(1), nullable=True)
    name: Mapped[str] = mapped_column(String(255))
    name_en: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    name_search: Mapped[str] = mapped_column(String(255))
    name_sort: Mapped[str] = mapped_column(String(255))
    parent_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("geo_places.id", ondelete="SET NULL"), nullable=True
    )
    region_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("geo_places.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lon: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    osm_ref: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    osm_checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


