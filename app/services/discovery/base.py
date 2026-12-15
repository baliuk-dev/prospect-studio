"""Source-independent discovery types and the DiscoverySource interface."""
from dataclasses import dataclass, field
from typing import Optional, Protocol

from app.services.contacts.extract import ContactValue


class SourceError(Exception):
    """A source failed for one request (after its own retries)."""


@dataclass(frozen=True)
class TagFilter:
    key: str
    value: str  # "*" = any value


@dataclass
class PlaceInfo:
    """A KATOTTG place as the source needs it."""

    id: int
    code: str
    name: str
    level: int
    category: Optional[str]
    osm_ref: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    region: Optional["PlaceInfo"] = None


@dataclass
class SearchArea:
    """Either an OSM area id (boundary) or a circle around a point."""

    kind: str  # "area" | "around"
    ref: str  # "relation:123", "way:5", "node:7"
    label: str
    area_id: Optional[int] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    radius_m: Optional[int] = None


@dataclass
class RawBusiness:
    source: str
    source_id: str
    name: str
    source_url: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    address: Optional[str] = None
    city: Optional[str] = None
    website: Optional[str] = None
    contacts: list[ContactValue] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


class DiscoverySource(Protocol):
    name: str

    def resolve_area(self, place: PlaceInfo) -> Optional[SearchArea]:
        """Where to search for this place, or None if the source cannot locate it."""

    def search(self, area: SearchArea, tags: list[TagFilter]) -> list[RawBusiness]:
        """Businesses inside the area that match ANY of the tags."""

