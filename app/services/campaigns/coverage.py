"""Market coverage (stage 11.2): place x category -> what is known about the market.

Cells are counted from the live leads (businesses.geo_place_id x category_id) on every
request; the date of the last search comes from search_coverage, which every DISCOVERY
job updates after each place x category it searched.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.database.readiness import STAGE_11_2
from app.models import Business, Category, GeoPlace
from app.models.automation import SearchCoverage
from app.models.crm import CrmStatus
from app.models.mixins import utcnow
from app.models.verification import WebsiteStatus
from app.services.crm.common import live_conditions
from app.services.schema_guard import ensure, is_ready
from app.workers.timeutil import as_utc

NO_SITE = (WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, WebsiteStatus.WEBSITE_NOT_FOUND)
MAX_PLACES = 300
FIELDS = ("found", "verified", "no_site", "in_work", "clients")


def record_search(db: Session, place_id: int, category_id: int, *, job_id: Optional[int],
                  received: int, when: Optional[datetime] = None) -> None:
    """Called by the DISCOVERY job after a place x category was searched successfully.
    Silently does nothing on a database without migration 0009."""
    if not is_ready(db, STAGE_11_2):
        return
    row = db.get(SearchCoverage, (place_id, category_id))
    when = when or utcnow()
    if row is None:
        db.add(SearchCoverage(place_id=place_id, category_id=category_id, last_searched_at=when,
                              last_job_id=job_id, last_received=received, searches=1))
    else:
        row.last_searched_at = when
        row.last_job_id = job_id
        row.last_received = received
        row.searches = (row.searches or 0) + 1


def _latest(current, value):
    if value is None:
        return current
    return value if current is None or value > current else current


def _empty() -> dict:
    return {name: 0 for name in FIELDS} | {"last_searched_at": None, "searches": 0}


def matrix(db: Session, *, region_id: Optional[int] = None,
           category_ids: Optional[list[int]] = None, place_ids: Optional[list[int]] = None,
           only_searched: bool = False, limit: int = MAX_PLACES) -> dict:
    """{categories, rows: [{place, cells: {category_id: cell}, total}], totals, ...}."""
    ensure(db, STAGE_11_2, "1.2.0", "кампанії пошуку, покриття ринку, імпорт")
    category_filter = [Category.is_active.is_(True)]
    if category_ids:
        category_filter.append(Category.id.in_(category_ids))
    categories = list(db.scalars(select(Category).where(*category_filter)
                                 .order_by(Category.name_uk, Category.id)))
    wanted = {c.id for c in categories}

    in_work = func.sum(case((Business.crm_status.in_(CrmStatus.IN_WORK), 1), else_=0))
    counts = (select(Business.geo_place_id, Business.category_id, func.count(Business.id),
                     func.sum(case((Business.website_status.is_not(None), 1), else_=0)),
                     func.sum(case((Business.website_status.in_(NO_SITE), 1), else_=0)),
                     in_work,
                     func.sum(case((Business.crm_status == CrmStatus.CLIENT, 1), else_=0)))
              .where(*live_conditions(), Business.geo_place_id.is_not(None),
                     Business.category_id.is_not(None))
              .group_by(Business.geo_place_id, Business.category_id))
    place_filter = []
    if region_id:
        place_filter.append(or_(GeoPlace.region_id == region_id, GeoPlace.id == region_id))
    if place_ids:
        place_filter.append(GeoPlace.id.in_(place_ids))
    if place_filter:
        counts = counts.join(GeoPlace, GeoPlace.id == Business.geo_place_id).where(*place_filter)

    cells: dict[int, dict[int, dict]] = {}
    for place_id, category_id, found, verified, no_site, work, clients in db.execute(counts):
        if category_id not in wanted:
            continue
        cell = cells.setdefault(place_id, {}).setdefault(category_id, _empty())
        cell.update(found=found, verified=int(verified or 0), no_site=int(no_site or 0),
                    in_work=int(work or 0), clients=int(clients or 0))

    searched = select(SearchCoverage)
    if place_filter:
        searched = searched.join(GeoPlace, GeoPlace.id == SearchCoverage.place_id) \
            .where(*place_filter)
    for row in db.scalars(searched):
        if row.category_id not in wanted:
            continue
        cell = cells.setdefault(row.place_id, {}).setdefault(row.category_id, _empty())
        cell["last_searched_at"] = as_utc(row.last_searched_at)
        cell["searches"] = row.searches

    if only_searched:
        cells = {pid: by_cat for pid, by_cat in cells.items()
                 if any(c["last_searched_at"] for c in by_cat.values())}
    if not category_ids:  # only the columns that have data
        used = {cid for by_cat in cells.values() for cid in by_cat}
        categories = [c for c in categories if c.id in used]
    places = {p.id: p for p in db.scalars(select(GeoPlace)
                                          .where(GeoPlace.id.in_(list(cells))))} if cells else {}
    regions_ids = {p.region_id for p in places.values() if p.region_id and p.region_id != p.id}
    regions = {r.id: r.name for r in db.scalars(
        select(GeoPlace).where(GeoPlace.id.in_(list(regions_ids))))} if regions_ids else {}

    rows = []
    for place_id, by_cat in cells.items():
        place = places.get(place_id)
        if place is None:
            continue
        total = _empty()
        for cell in by_cat.values():
            for name in FIELDS:
                total[name] += cell[name]
            total["last_searched_at"] = _latest(total["last_searched_at"],
                                                cell["last_searched_at"])
            total["searches"] += cell["searches"]
        region = regions.get(place.region_id) if place.region_id != place.id else None
        rows.append({"place": {"id": place.id, "name": place.name, "region": region},
                     "cells": {str(cid): cell for cid, cell in by_cat.items()}, "total": total})
    rows.sort(key=lambda r: (-r["total"]["found"], r["place"]["name"]))
    truncated = len(rows) > limit
    rows = rows[:limit]
    totals = _empty()
    for row in rows:
        for name in FIELDS:
            totals[name] += row["total"][name]
    column_totals = {}
    for category in categories:
        column = _empty()
        for row in rows:
            cell = row["cells"].get(str(category.id))
            if cell:
                for name in FIELDS:
                    column[name] += cell[name]
                column["last_searched_at"] = _latest(column["last_searched_at"],
                                                     cell["last_searched_at"])
        column_totals[str(category.id)] = column
    return {"categories": [{"id": c.id, "name": c.name_uk, "slug": c.slug} for c in categories],
            "rows": rows, "totals": totals, "column_totals": column_totals,
            "truncated": truncated, "limit": limit}

