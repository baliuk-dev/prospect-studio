"""Creating discovery jobs: validate the request and plan the work units."""
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.core.errors import ValidationAppError
from app.models import Category, GeoPlace, Job
from app.models.job import JobType
from app.services.discovery.sources.overpass import SOURCE_NAME
from app.services.geo.queries import SEARCHABLE
from app.workers.queue import create_job


def _places(db: Session, place_ids: list[int], all_ukraine: bool) -> list[GeoPlace]:
    if all_ukraine:
        statement = select(GeoPlace).where(GeoPlace.is_active.is_(True), GeoPlace.level == 1)
        return list(db.scalars(statement.order_by(GeoPlace.name_sort, GeoPlace.id)))
    found = {
        place.id: place
        for place in db.scalars(
            select(GeoPlace).where(
                GeoPlace.id.in_(place_ids), GeoPlace.is_active.is_(True), SEARCHABLE
            )
        )
    }
    missing = [pid for pid in place_ids if pid not in found]
    if missing:
        raise ValidationAppError(
            "Деякі населені пункти не знайдено або в них не можна шукати",
            details={"place_ids": missing},
        )
    return [found[pid] for pid in place_ids]


def _categories(db: Session, category_ids: list[int]) -> list[Category]:
    found = {
        category.id: category
        for category in db.scalars(
            select(Category)
            .options(selectinload(Category.tags))
            .where(Category.id.in_(category_ids), Category.is_active.is_(True))
        )
    }
    missing = [cid for cid in category_ids if cid not in found]
    if missing:
        raise ValidationAppError(
            "Деякі категорії не знайдено або вимкнено", details={"category_ids": missing}
        )
    without_tags = [
        found[cid].name_uk for cid in category_ids
        if not any(tag.source == SOURCE_NAME for tag in found[cid].tags)
    ]
    if without_tags:
        raise ValidationAppError(
            "У категорій немає тегів OpenStreetMap, тож шукати нема за чим: "
            + ", ".join(without_tags)
            + ". Додай теги в Settings → Категорії.",
            details={"categories": without_tags},
        )
    return [found[cid] for cid in category_ids]


def plan_units(places: list[GeoPlace], categories: list[Category]) -> list[list[int]]:
    """One unit = one place x one category = one source request."""
    return [[place.id, category.id] for place in places for category in categories]


def create_discovery_job(
    db: Session, *, place_ids: list[int], category_ids: list[int], all_ukraine: bool,
    settings: Settings,
) -> Job:
    places = _places(db, place_ids, all_ukraine)
    if not places:
        raise ValidationAppError("Довідник географії порожній: спершу імпортуй КАТОТТГ")
    categories = _categories(db, category_ids)
    units = plan_units(places, categories)
    if len(units) > settings.discovery_max_units:
        raise ValidationAppError(
            f"Забагато запитів ({len(units)}). Максимум {settings.discovery_max_units}: "
            "зменш кількість місць або категорій"
        )

    where = "Уся Україна" if all_ukraine else ", ".join(p.name for p in places[:3])
    if not all_ukraine and len(places) > 3:
        where += f" та ще {len(places) - 3}"
    what = ", ".join(c.name_uk for c in categories[:3])
    if len(categories) > 3:
        what += f" та ще {len(categories) - 3}"

    return create_job(
        db,
        job_type=JobType.DISCOVERY,
        title=f"{what} · {where}",
        payload={
            "place_ids": [place.id for place in places],
            "category_ids": [category.id for category in categories],
            "all_ukraine": all_ukraine,
        },
        progress_total=len(units),
    )

