"""DISCOVERY job handler: place x category units, one source request per unit.

The cursor stores the planned units and the index of the next one, so a paused,
failed or interrupted job continues exactly where it stopped.
"""
import logging
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models import Category, GeoPlace
from app.models.job import EventLevel
from app.services.campaigns.coverage import record_search
from app.services.discovery.areas import region_name_of, resolve_search_area
from app.services.discovery.base import DiscoverySource, SearchArea, SourceError, TagFilter
from app.services.discovery.jobs import plan_units
from app.services.discovery.sources.overpass import OverpassSource
from app.services.discovery.storage import store_batch
from app.workers.context import JobContext, JobFailed

logger = logging.getLogger(__name__)

SourceFactory = Callable[[JobContext], DiscoverySource]


def default_source_factory(ctx: JobContext) -> DiscoverySource:
    return OverpassSource.from_settings(ctx.settings, sleeper=ctx.sleep)


def _initial_units(ctx: JobContext) -> list[list[int]]:
    payload = ctx.payload
    db = ctx.db
    places = [db.get(GeoPlace, pid) for pid in payload.get("place_ids", [])]
    categories = [db.get(Category, cid) for cid in payload.get("category_ids", [])]
    return plan_units([p for p in places if p], [c for c in categories if c])


def make_discovery_handler(source_factory: SourceFactory = default_source_factory):
    def handle(ctx: JobContext) -> None:
        db = ctx.db
        cursor = ctx.cursor
        units = cursor.get("units")
        if units is None:
            units = _initial_units(ctx)
            cursor = {"units": units, "next": 0, "failed_units": 0}
            ctx.checkpoint(cursor=cursor, progress_total=len(units), progress_done=0)
        if not units:
            raise JobFailed("Немає що шукати: місця або категорії більше недоступні")

        source = source_factory(ctx)
        areas: dict[int, SearchArea | None] = {}
        try:
            start = int(cursor.get("next", 0))
            failed_units = int(cursor.get("failed_units", 0))
            for index in range(start, len(units)):
                place_id, category_id = units[index]
                errors = 0
                stats = None
                place = db.get(GeoPlace, place_id)
                category = db.scalar(
                    select(Category).options(selectinload(Category.tags))
                    .where(Category.id == category_id)
                )
                label = f"{place.name if place else place_id} · " \
                        f"{category.name_uk if category else category_id}"
                tags = [
                    TagFilter(tag.tag_key, tag.tag_value)
                    for tag in (category.tags if category else [])
                    if tag.source == source.name
                ]

                if place is None or category is None:
                    ctx.event(f"{label}: місце або категорію видалено, пропущено",
                              level=EventLevel.WARNING)
                elif not tags:
                    ctx.event(f"{label}: у категорії немає тегів для {source.name}, пропущено",
                              level=EventLevel.WARNING)
                else:
                    try:
                        if place.id not in areas:
                            areas[place.id] = resolve_search_area(db, place, source)
                        area = areas[place.id]
                        if area is None:
                            raise SourceError(
                                "не вдалося знайти це місце в OpenStreetMap"
                            )
                        items = source.search(area, tags)
                    except SourceError as exc:
                        errors = 1
                        failed_units += 1
                        ctx.event(f"{label}: {exc}", level=EventLevel.ERROR, source=source.name)
                    else:
                        stats = store_batch(
                            db, items, place=place, region_name=region_name_of(db, place),
                            category=category, job_id=ctx.job_id,
                            dedup_distance_m=ctx.settings.dedup_distance_m,
                        )
                        # Stage 11.2: the market coverage remembers this search.
                        record_search(db, place.id, category.id, job_id=ctx.job_id,
                                      received=stats.received)
                        ctx.event(
                            f"{label}: отримано {stats.received}, нових {stats.created}, "
                            f"вже відомих {stats.updated}, об'єднано дублікатів {stats.merged}, "
                            f"на перевірку {stats.candidates}",
                            source=source.name,
                        )

                ctx.checkpoint(
                    cursor={"units": units, "next": index + 1, "failed_units": failed_units},
                    progress_done=index + 1,
                    found=stats.created if stats else 0,
                    processed=stats.received if stats else 0,
                    duplicates=(stats.merged + stats.candidates) if stats else 0,
                    errors=errors,
                )
            if failed_units and failed_units >= len(units):
                raise JobFailed("Жоден запит не вдався. Деталі в журналі завдання")
        finally:
            close = getattr(source, "close", None)
            if callable(close):
                close()

    return handle

