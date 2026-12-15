"""Helpers for stage 5 tests: a small geography, a fake source, job running."""
from typing import Optional

from sqlalchemy import select

from app.core.config import get_settings
from app.core.text import normalize_search, uk_sort_key
from app.database.session import get_session_factory
from app.models import Category, GeoPlace
from app.services.contacts.extract import contacts_from_osm_tags
from app.services.discovery.base import RawBusiness, SearchArea, SourceError
from app.services.discovery.orchestrator import make_discovery_handler
from app.services.geo.place_types import CITY, OBLAST, SPECIAL_CITY
from app.workers import queue
from app.workers.runner import run_job


def add_place(db, code, name, level, category, parent=None, region=None) -> GeoPlace:
    place = GeoPlace(
        katottg_code=code, level=level, category=category, name=name,
        name_search=normalize_search(name), name_sort=uk_sort_key(name),
        parent_id=parent.id if parent else None,
        region_id=region.id if region else None, is_active=True,
    )
    db.add(place)
    db.flush()
    if level == 1:
        place.region_id = place.id
    return place


def make_geography(db) -> dict:
    oblast = add_place(db, "UA46000000000000001", "Львівська", 1, OBLAST)
    lviv = add_place(db, "UA46000000000000002", "Львів", 4, CITY, parent=oblast, region=oblast)
    yavoriv = add_place(db, "UA46000000000000003", "Яворів", 4, CITY, parent=oblast, region=oblast)
    kyiv = add_place(db, "UA80000000000093317", "Київ", 1, SPECIAL_CITY)
    db.commit()
    return {"oblast": oblast, "lviv": lviv, "yavoriv": yavoriv, "kyiv": kyiv}


def category(db, slug: str) -> Category:
    return db.scalar(select(Category).where(Category.slug == slug))


def raw(osm_id: int, name: str, lat=49.84, lon=24.03, kind="node", **tags) -> RawBusiness:
    all_tags = {"name": name, **tags}
    return RawBusiness(
        source="osm", source_id=f"{kind}/{osm_id}",
        source_url=f"https://www.openstreetmap.org/{kind}/{osm_id}",
        name=name, lat=lat, lon=lon, address=tags.get("addr:street"),
        contacts=contacts_from_osm_tags(all_tags),
        website=tags.get("website"),
        raw={"type": kind, "id": osm_id, "tags": all_tags},
    )


class FakeSource:
    """results: {(place_code, first_tag_value): [RawBusiness]}; errors: codes that fail."""

    name = "osm"

    def __init__(self, results=None, fail_codes=(), unknown_codes=(), on_search=None):
        self.results = results or {}
        self.fail_codes = set(fail_codes)
        self.unknown_codes = set(unknown_codes)
        self.on_search = on_search
        self.calls: list[tuple[str, str]] = []
        self.closed = False

    def resolve_area(self, place) -> Optional[SearchArea]:
        if place.code in self.unknown_codes:
            return None
        return SearchArea(kind="area", ref=f"relation:{place.id}", label=place.name,
                          area_id=3_600_000_000 + place.id, lat=49.8, lon=24.0)

    def search(self, area, tags):
        code = area.label
        self.calls.append((code, tags[0].value))
        if self.on_search:
            self.on_search(len(self.calls))
        if code in self.fail_codes:
            raise SourceError("Overpass HTTP 504 (після 5 спроб)")
        return list(self.results.get((code, tags[0].value), []))

    def close(self):
        self.closed = True


def run_claimed(job_id: int, source: FakeSource, stop_event=None) -> str:
    factory = get_session_factory()
    with factory() as db:
        claimed = queue.claim_next(db)
        assert claimed == job_id
    handlers = {"DISCOVERY": make_discovery_handler(lambda ctx: source)}
    return run_job(factory, job_id, handlers, get_settings(), stop_event)

