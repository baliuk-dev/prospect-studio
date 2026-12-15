"""OpenStreetMap Overpass API adapter.

Polite use: one request at a time per endpoint, a minimum interval between requests,
retries with exponential backoff, respect for 429 / Retry-After. No limits are bypassed.
"""
import email.utils
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Callable, Optional

import httpx

from app.core.config import Settings
from app.core.text import clean_text
from app.services.contacts.extract import contacts_from_osm_tags, website_from_osm_tags
from app.services.discovery.base import (
    PlaceInfo,
    RawBusiness,
    SearchArea,
    SourceError,
    TagFilter,
)
from app.services.geo.place_types import CITY, RURAL, SPECIAL_CITY, URBAN, VILLAGE

logger = logging.getLogger(__name__)

SOURCE_NAME = "osm"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
AREA_OFFSET = {"relation": 3_600_000_000, "way": 2_400_000_000}
# Search radius when a settlement exists in OSM only as a point.
RADIUS_BY_CATEGORY = {CITY: 6000, URBAN: 3000, VILLAGE: 1500, RURAL: 1500, SPECIAL_CITY: 15000}
DEFAULT_RADIUS = 3000


class _RateLimiter:
    """Shared by all clients of one endpoint: serialises requests and spaces them out."""

    _instances: dict[str, "_RateLimiter"] = {}
    _guard = threading.Lock()

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.last_finished = 0.0

    @classmethod
    def for_url(cls, url: str) -> "_RateLimiter":
        with cls._guard:
            if url not in cls._instances:
                cls._instances[url] = cls()
            return cls._instances[url]


def quote(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def tag_selector(tag: TagFilter) -> str:
    if tag.value == "*":
        return f"[{quote(tag.key)}]"
    return f"[{quote(tag.key)}={quote(tag.value)}]"


def build_lookup_query(code: str, timeout: int = 60) -> str:
    selector = f"[{quote('katotth')}={quote(code)}]"
    return (
        f"[out:json][timeout:{timeout}];\n"
        f"(relation{selector};way{selector};node{selector};);\n"
        "out tags center;"
    )


def build_name_lookup_query(name: str, region_area_id: int, timeout: int = 60) -> str:
    named = f"[{quote('name')}={quote(name)}]"
    return (
        f"[out:json][timeout:{timeout}];\n"
        f"area(id:{region_area_id})->.region;\n"
        f'(relation{named}["boundary"="administrative"](area.region);'
        f'node{named}["place"](area.region););\n'
        "out tags center;"
    )


def _area_filter(area: SearchArea) -> str:
    if area.kind == "area":
        return "(area.searchArea)"
    return f"(around:{int(area.radius_m or DEFAULT_RADIUS)},{area.lat:.7f},{area.lon:.7f})"


def build_search_query(area: SearchArea, tags: list[TagFilter], timeout: int) -> str:
    if not tags:
        raise ValueError("At least one tag is required")
    lines = [f"[out:json][timeout:{timeout}];"]
    if area.kind == "area":
        lines.append(f"area(id:{area.area_id})->.searchArea;")
    lines.append("(")
    location = _area_filter(area)
    for tag in tags:
        lines.append(f"  nwr{tag_selector(tag)}{location};")
    lines.append(");")
    lines.append("out center tags;")
    return "\n".join(lines)


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        moment = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0.0, (moment - datetime.now(timezone.utc)).total_seconds())


def area_from_ref(ref: str, *, label: str, lat=None, lon=None, radius_m=None) -> Optional[SearchArea]:
    kind, _, raw_id = ref.partition(":")
    if not raw_id.isdigit():
        return None
    if kind in AREA_OFFSET:
        return SearchArea(kind="area", ref=ref, label=label,
                          area_id=AREA_OFFSET[kind] + int(raw_id), lat=lat, lon=lon)
    if kind == "node" and lat is not None and lon is not None:
        return SearchArea(kind="around", ref=ref, label=label, lat=lat, lon=lon,
                          radius_m=radius_m or DEFAULT_RADIUS)
    return None


def _coords(element: dict) -> tuple[Optional[float], Optional[float]]:
    if "lat" in element and "lon" in element:
        return element["lat"], element["lon"]
    center = element.get("center") or {}
    return center.get("lat"), center.get("lon")


def _address(tags: dict) -> Optional[str]:
    street = clean_text(tags.get("addr:street") or tags.get("addr:place"))
    house = clean_text(tags.get("addr:housenumber"))
    if tags.get("addr:full"):
        return clean_text(tags["addr:full"])[:500]
    if street and house:
        return f"{street}, {house}"[:500]
    return street[:500] or None


def element_to_business(element: dict) -> Optional[RawBusiness]:
    tags = element.get("tags") or {}
    name = clean_text(tags.get("name") or tags.get("name:uk") or tags.get("brand"))
    if not name:
        return None
    kind, osm_id = element.get("type"), element.get("id")
    if kind not in ("node", "way", "relation") or osm_id is None:
        return None
    lat, lon = _coords(element)
    return RawBusiness(
        source=SOURCE_NAME,
        source_id=f"{kind}/{osm_id}",
        source_url=f"https://www.openstreetmap.org/{kind}/{osm_id}",
        name=name[:255],
        lat=lat,
        lon=lon,
        address=_address(tags),
        city=clean_text(tags.get("addr:city")) or None,
        website=website_from_osm_tags(tags),
        contacts=contacts_from_osm_tags(tags),
        raw={"type": kind, "id": osm_id, "tags": tags},
    )


class OverpassClient:
    def __init__(
        self, *, url: str, timeout_seconds: int, max_retries: int, min_interval: float,
        user_agent: str, max_response_bytes: int,
        transport: Optional[httpx.BaseTransport] = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.url = url
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.min_interval = min_interval
        self.max_response_bytes = max_response_bytes
        self.sleeper = sleeper
        self.limiter = _RateLimiter.for_url(url)
        self.http = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds + 30, connect=20),
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            transport=transport,
            follow_redirects=False,
        )

    def close(self) -> None:
        self.http.close()

    def _backoff(self, attempt: int) -> float:
        return min(120.0, 5.0 * (2 ** attempt))

    def _send(self, query: str) -> httpx.Response:
        with self.limiter.lock:
            wait = self.limiter.last_finished + self.min_interval - time.monotonic()
            if wait > 0:
                self.sleeper(wait)
            try:
                return self.http.post(self.url, data={"data": query})
            finally:
                self.limiter.last_finished = time.monotonic()

    def query(self, query: str) -> dict:
        last_error = "невідома помилка"
        for attempt in range(self.max_retries + 1):
            delay: Optional[float] = None
            try:
                response = self._send(query)
            except httpx.TimeoutException:
                last_error = "тайм-аут з'єднання з Overpass"
            except httpx.TransportError as exc:
                last_error = f"мережева помилка: {type(exc).__name__}"
            else:
                if response.status_code == 200:
                    if len(response.content) > self.max_response_bytes:
                        raise SourceError("Відповідь Overpass завелика. Зменш область або категорію")
                    try:
                        data = response.json()
                    except ValueError:
                        last_error = "Overpass повернув не JSON"
                    else:
                        remark = str(data.get("remark") or "")
                        if "runtime error" in remark.lower():
                            last_error = f"Overpass: {remark[:200]}"
                        else:
                            return data
                elif response.status_code in RETRYABLE_STATUS:
                    last_error = f"Overpass HTTP {response.status_code}"
                    delay = parse_retry_after(response.headers.get("Retry-After"))
                else:
                    raise SourceError(
                        f"Overpass відхилив запит (HTTP {response.status_code})"
                    )
            if attempt >= self.max_retries:
                break
            wait = delay if delay is not None else self._backoff(attempt)
            logger.warning("Overpass: %s, retry %s in %.0fs", last_error, attempt + 1, wait)
            self.sleeper(min(wait, 600.0))
        raise SourceError(f"{last_error} (після {self.max_retries + 1} спроб)")


class OverpassSource:
    name = SOURCE_NAME

    def __init__(self, client: OverpassClient, *, timeout_seconds: int) -> None:
        self.client = client
        self.timeout_seconds = timeout_seconds

    @classmethod
    def from_settings(
        cls, settings: Settings, *, sleeper: Callable[[float], None] = time.sleep,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> "OverpassSource":
        client = OverpassClient(
            url=settings.overpass_url,
            timeout_seconds=settings.overpass_timeout_seconds,
            max_retries=settings.overpass_max_retries,
            min_interval=settings.overpass_min_interval_seconds,
            user_agent=settings.overpass_user_agent,
            max_response_bytes=settings.overpass_max_response_mb * 1024 * 1024,
            transport=transport,
            sleeper=sleeper,
        )
        return cls(client, timeout_seconds=settings.overpass_timeout_seconds)

    def close(self) -> None:
        self.client.close()

    @staticmethod
    def _pick(elements: list[dict]) -> Optional[dict]:
        def rank(element: dict) -> tuple:
            tags = element.get("tags") or {}
            kind_rank = {"relation": 0, "way": 1, "node": 2}.get(element.get("type"), 9)
            admin = 0 if tags.get("boundary") == "administrative" else 1
            return (kind_rank, admin, element.get("id", 0))

        usable = [el for el in elements if el.get("type") in ("relation", "way", "node")]
        return min(usable, key=rank) if usable else None

    def _to_area(self, element: dict, place: PlaceInfo) -> Optional[SearchArea]:
        lat, lon = _coords(element)
        ref = f"{element['type']}:{element['id']}"
        radius = RADIUS_BY_CATEGORY.get(place.category or "", DEFAULT_RADIUS)
        return area_from_ref(ref, label=place.name, lat=lat, lon=lon, radius_m=radius)

    def resolve_area(self, place: PlaceInfo) -> Optional[SearchArea]:
        if place.osm_ref:
            radius = RADIUS_BY_CATEGORY.get(place.category or "", DEFAULT_RADIUS)
            area = area_from_ref(place.osm_ref, label=place.name, lat=place.lat,
                                 lon=place.lon, radius_m=radius)
            if area is not None:
                return area

        data = self.client.query(build_lookup_query(place.code))
        element = self._pick(data.get("elements") or [])
        if element is not None:
            return self._to_area(element, place)

        # Fallback: the same name inside the region, accepted only if unambiguous.
        if place.region is None or place.region.id == place.id:
            return None
        region_area = self.resolve_area(place.region)
        if region_area is None or region_area.kind != "area":
            return None
        data = self.client.query(build_name_lookup_query(place.name, region_area.area_id))
        elements = data.get("elements") or []
        relations = [el for el in elements if el.get("type") == "relation"]
        nodes = [el for el in elements if el.get("type") == "node"]
        if len(relations) == 1:
            return self._to_area(relations[0], place)
        if not relations and len(nodes) == 1:
            return self._to_area(nodes[0], place)
        return None

    def search(self, area: SearchArea, tags: list[TagFilter]) -> list[RawBusiness]:
        data = self.client.query(build_search_query(area, tags, self.timeout_seconds))
        result: list[RawBusiness] = []
        seen: set[str] = set()
        for element in data.get("elements") or []:
            business = element_to_business(element)
            if business is None or business.source_id in seen:
                continue
            seen.add(business.source_id)
            result.append(business)
        return result

