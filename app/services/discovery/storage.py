"""Idempotent storage of discovered businesses: upsert by (source, source_id)."""
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Business, BusinessSource, Category, GeoPlace
from app.models.mixins import utcnow
from app.services.contacts.base import ContactMethod, FoundContact
from app.services.contacts.store import add_contacts
from app.services.deduplication.normalize import normalize_name
from app.services.deduplication.service import check_new_business, resolve_live
from app.services.discovery.base import RawBusiness
from app.services.geo.place_types import SPECIAL_CITY


@dataclass
class BatchStats:
    received: int = 0
    created: int = 0
    updated: int = 0
    merged: int = 0
    candidates: int = 0


def _add_contacts(db: Session, business: Business, raw: RawBusiness) -> None:
    """Same rules as contact collection: insert-only, one primary contact per type."""
    add_contacts(db, business.id, [
        FoundContact(type=value.type, raw=value.raw, normalized=value.normalized,
                     source=raw.source, source_url=raw.source_url, method=ContactMethod.TAG)
        for value in raw.contacts
    ])


def _fill_missing(business: Business, raw: RawBusiness) -> None:
    for field, value in (
        ("address", raw.address), ("lat", raw.lat), ("lon", raw.lon), ("website_url", raw.website),
    ):
        if getattr(business, field) is None and value is not None:
            setattr(business, field, value)


def store_batch(
    db: Session, items: list[RawBusiness], *, place: GeoPlace, region_name: Optional[str],
    category: Category, job_id: Optional[int], dedup_distance_m: float,
) -> BatchStats:
    """Store one source response. Does not commit: the caller commits with the cursor."""
    stats = BatchStats(received=len(items))
    city_name = place.name if place.level != 1 or place.category == SPECIAL_CITY else None

    for raw in items:
        source = db.scalar(
            select(BusinessSource).where(
                BusinessSource.source == raw.source, BusinessSource.source_id == raw.source_id
            )
        )
        if source is not None:
            source.raw = raw.raw
            source.fetched_at = utcnow()
            source.source_url = raw.source_url
            source.job_id = job_id
            business = resolve_live(db, db.get(Business, source.business_id))
            if source.business_id != business.id:
                source.business_id = business.id
            _fill_missing(business, raw)
            _add_contacts(db, business, raw)
            stats.updated += 1
            continue

        business = Business(
            name=raw.name,
            name_normalized=normalize_name(raw.name) or raw.name.lower()[:255],
            category_id=category.id,
            geo_place_id=place.id,
            region_name=region_name,
            city_name=city_name or raw.city,
            address=raw.address,
            lat=raw.lat,
            lon=raw.lon,
            website_url=raw.website,
            is_deleted=False,
        )
        db.add(business)
        db.flush()
        db.add(BusinessSource(
            business_id=business.id,
            source=raw.source,
            source_id=raw.source_id,
            source_url=raw.source_url,
            raw=raw.raw,
            job_id=job_id,
        ))
        _add_contacts(db, business, raw)
        outcome = check_new_business(db, business, max_distance_m=dedup_distance_m)
        if outcome.merged_into is not None:
            stats.merged += 1
        else:
            stats.created += 1
            stats.candidates += outcome.candidates
    db.flush()
    return stats

