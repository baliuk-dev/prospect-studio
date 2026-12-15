"""Read-side queries over the geography dictionary."""
from typing import Optional

from sqlalchemy import and_, case, false, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import NotFoundError
from app.core.text import normalize_search
from app.models import GeoImport, GeoPlace
from app.schemas.geo import (
    GeoNode,
    GeoPlaceBrief,
    GeoPlaceDetail,
    GeoPlaceSearchResponse,
    GeoStats,
    LevelCount,
)
from app.services.geo.place_types import LEVEL_LABELS, SPECIAL_CITY, place_type_label
from app.services.geo.reports import import_info

# Places a business can be searched in: settlements and cities with special status.
SEARCHABLE = or_(
    GeoPlace.level == 4,
    and_(GeoPlace.level == 1, GeoPlace.category == SPECIAL_CITY),
)


def _node(place: GeoPlace) -> GeoNode:
    return GeoNode(
        id=place.id,
        code=place.katottg_code,
        name=place.name,
        level=place.level,
        category=place.category,
        category_label=place_type_label(place.category),
    )


def _brief(
    place: GeoPlace,
    parent: Optional[GeoPlace],
    grand: Optional[GeoPlace],
    region: Optional[GeoPlace],
) -> GeoPlaceBrief:
    hromada = parent if parent is not None and parent.level == 3 else None
    raion: Optional[GeoPlace] = None
    if hromada is not None and grand is not None and grand.level == 2:
        raion = grand
    elif parent is not None and parent.level == 2:
        raion = parent
    node = _node(place)
    return GeoPlaceBrief(
        **node.model_dump(),
        region_name=region.name if region is not None else None,
        raion_name=raion.name if raion is not None else None,
        hromada_name=hromada.name if hromada is not None else None,
    )


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _scope_condition(scope: GeoPlace, parent, grand):
    if scope.level == 1:
        return GeoPlace.region_id == scope.id
    if scope.level == 2:
        return or_(grand.id == scope.id, parent.id == scope.id)
    if scope.level == 3:
        return parent.id == scope.id
    if scope.level == 4:
        return GeoPlace.id == scope.id
    return false()


def search_places(
    db: Session,
    *,
    q: Optional[str],
    scope_id: Optional[int],
    limit: int,
    offset: int,
) -> GeoPlaceSearchResponse:
    parent = aliased(GeoPlace)
    grand = aliased(GeoPlace)
    region = aliased(GeoPlace)

    conditions = [GeoPlace.is_active.is_(True), SEARCHABLE]
    ordering = [GeoPlace.name_sort, GeoPlace.id]

    normalized = normalize_search(q or "")
    if normalized:
        escaped = _escape_like(normalized)
        conditions.append(GeoPlace.name_search.like(f"%{escaped}%", escape="\\"))
        # Names that start with the query come first.
        prefix_rank = case((GeoPlace.name_search.like(f"{escaped}%", escape="\\"), 0), else_=1)
        ordering.insert(0, prefix_rank)

    if scope_id is not None:
        scope = db.get(GeoPlace, scope_id)
        if scope is None:
            raise NotFoundError("Область пошуку не знайдено")
        conditions.append(_scope_condition(scope, parent, grand))

    def joined(statement):
        return (
            statement.outerjoin(parent, GeoPlace.parent_id == parent.id)
            .outerjoin(grand, parent.parent_id == grand.id)
            .outerjoin(region, GeoPlace.region_id == region.id)
        )

    total = (
        db.scalar(
            joined(select(func.count(GeoPlace.id)).select_from(GeoPlace)).where(*conditions)
        )
        or 0
    )
    rows = db.execute(
        joined(select(GeoPlace, parent, grand, region).select_from(GeoPlace))
        .where(*conditions)
        .order_by(*ordering)
        .limit(limit)
        .offset(offset)
    ).all()

    return GeoPlaceSearchResponse(
        items=[_brief(place, p, g, r) for place, p, g, r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def list_children(db: Session, parent_id: Optional[int]) -> list[GeoNode]:
    statement = select(GeoPlace).where(GeoPlace.is_active.is_(True))
    if parent_id is None:
        statement = statement.where(GeoPlace.level == 1)
    else:
        if db.get(GeoPlace, parent_id) is None:
            raise NotFoundError("Об'єкт не знайдено")
        statement = statement.where(GeoPlace.parent_id == parent_id)
    statement = statement.order_by(GeoPlace.name_sort, GeoPlace.id)
    return [_node(place) for place in db.scalars(statement)]


def get_place_detail(db: Session, place_id: int) -> GeoPlaceDetail:
    place = db.get(GeoPlace, place_id)
    if place is None:
        raise NotFoundError("Об'єкт не знайдено")

    ancestors: list[GeoNode] = []
    seen = {place.id}
    current = place
    while current.parent_id is not None and current.parent_id not in seen and len(ancestors) < 6:
        parent = db.get(GeoPlace, current.parent_id)
        if parent is None:
            break
        ancestors.append(_node(parent))
        seen.add(parent.id)
        current = parent
    ancestors.reverse()

    children_count = (
        db.scalar(
            select(func.count(GeoPlace.id)).where(
                GeoPlace.parent_id == place.id, GeoPlace.is_active.is_(True)
            )
        )
        or 0
    )
    return GeoPlaceDetail(
        **_node(place).model_dump(),
        name_en=place.name_en,
        is_active=place.is_active,
        ancestors=ancestors,
        children_count=children_count,
    )


def get_stats(db: Session) -> GeoStats:
    rows = db.execute(
        select(GeoPlace.level, func.count(GeoPlace.id))
        .where(GeoPlace.is_active.is_(True))
        .group_by(GeoPlace.level)
    ).all()
    counts = {level: count for level, count in rows}
    inactive = (
        db.scalar(select(func.count(GeoPlace.id)).where(GeoPlace.is_active.is_(False))) or 0
    )
    last = db.scalar(select(GeoImport).order_by(GeoImport.id.desc()).limit(1))
    total = sum(counts.values())
    return GeoStats(
        loaded=total > 0,
        total_active=total,
        inactive=inactive,
        by_level=[
            LevelCount(level=level, label=LEVEL_LABELS[level], count=counts.get(level, 0))
            for level in range(1, 6)
        ],
        last_import=import_info(last) if last is not None else None,
    )

