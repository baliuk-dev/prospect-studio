"""Map KATOTTG places to source search areas, caching the OSM match in geo_places."""
from typing import Optional

from sqlalchemy.orm import Session

from app.models import GeoPlace
from app.models.mixins import utcnow
from app.services.discovery.base import DiscoverySource, PlaceInfo, SearchArea


def place_info(db: Session, place: GeoPlace) -> PlaceInfo:
    region: Optional[PlaceInfo] = None
    if place.region_id and place.region_id != place.id:
        region_place = db.get(GeoPlace, place.region_id)
        if region_place is not None:
            region = PlaceInfo(
                id=region_place.id, code=region_place.katottg_code, name=region_place.name,
                level=region_place.level, category=region_place.category,
                osm_ref=region_place.osm_ref, lat=region_place.lat, lon=region_place.lon,
            )
    return PlaceInfo(
        id=place.id, code=place.katottg_code, name=place.name, level=place.level,
        category=place.category, osm_ref=place.osm_ref, lat=place.lat, lon=place.lon,
        region=region,
    )


def region_name_of(db: Session, place: GeoPlace) -> Optional[str]:
    if place.level == 1:
        return place.name
    if place.region_id:
        region = db.get(GeoPlace, place.region_id)
        return region.name if region is not None else None
    return None


def resolve_search_area(
    db: Session, place: GeoPlace, source: DiscoverySource
) -> Optional[SearchArea]:
    """Ask the source where the place is and remember the answer (not committed here)."""
    area = source.resolve_area(place_info(db, place))
    place.osm_checked_at = utcnow()
    if area is not None and area.ref != place.osm_ref:
        place.osm_ref = area.ref
        if area.lat is not None and area.lon is not None:
            place.lat, place.lon = area.lat, area.lon
    return area

