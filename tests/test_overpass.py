import httpx
import pytest

from app.services.discovery.base import PlaceInfo, SourceError, TagFilter
from app.services.discovery.sources.overpass import (
    OverpassClient,
    OverpassSource,
    area_from_ref,
    build_search_query,
    element_to_business,
    parse_retry_after,
    tag_selector,
)
from app.services.geo.place_types import CITY, OBLAST, VILLAGE


def make_source(handler, sleeps=None, retries=3):
    sleeps = sleeps if sleeps is not None else []
    client = OverpassClient(
        url="https://overpass.test/api/interpreter", timeout_seconds=60, max_retries=retries,
        min_interval=0, user_agent="test", max_response_bytes=10_000_000,
        transport=httpx.MockTransport(handler), sleeper=sleeps.append,
    )
    return OverpassSource(client, timeout_seconds=60)


def ok(elements, remark=None):
    body = {"elements": elements}
    if remark:
        body["remark"] = remark
    return httpx.Response(200, json=body)


def test_tag_selector_quotes_values():
    assert tag_selector(TagFilter("amenity", "cafe")) == '["amenity"="cafe"]'
    assert tag_selector(TagFilter("shop", "*")) == '["shop"]'
    assert tag_selector(TagFilter("name", 'a"b')) == '["name"="a\\"b"]'


def test_search_query_for_area_and_for_point():
    area = area_from_ref("relation:421866", label="Київ")
    assert area.area_id == 3_600_421_866
    query = build_search_query(area, [TagFilter("amenity", "cafe")], 180)
    assert "area(id:3600421866)->.searchArea;" in query
    assert 'nwr["amenity"="cafe"](area.searchArea);' in query
    assert query.startswith("[out:json][timeout:180];")
    assert query.endswith("out center tags;")

    point = area_from_ref("node:5", label="Село", lat=49.5, lon=24.1, radius_m=1500)
    assert point.kind == "around"
    assert "(around:1500,49.5000000,24.1000000)" in build_search_query(point, [TagFilter("shop", "*")], 60)
    assert area_from_ref("node:5", label="x") is None
    assert area_from_ref("bad", label="x") is None


def test_element_to_business():
    element = {
        "type": "way", "id": 77, "center": {"lat": 49.84, "lon": 24.03},
        "tags": {"name": " Кава  Хаус ", "addr:street": "вулиця Городоцька", "addr:housenumber": "5",
                 "phone": "067 123 45 67", "website": "kava.ua", "amenity": "cafe"},
    }
    business = element_to_business(element)
    assert business.source_id == "way/77"
    assert business.source_url == "https://www.openstreetmap.org/way/77"
    assert business.name == "Кава Хаус"
    assert (business.lat, business.lon) == (49.84, 24.03)
    assert business.address == "вулиця Городоцька, 5"
    assert business.website == "https://kava.ua"
    assert [c.normalized for c in business.contacts] == ["+380671234567"]
    assert element_to_business({"type": "node", "id": 1, "tags": {"amenity": "cafe"}}) is None


def test_retry_after_parsing():
    assert parse_retry_after("30") == 30.0
    assert parse_retry_after(None) is None
    assert parse_retry_after("garbage") is None
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0


def test_client_retries_on_429_and_respects_retry_after():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        if len(calls) == 2:
            return httpx.Response(504)
        return ok([{"type": "node", "id": 1, "lat": 1, "lon": 2, "tags": {"name": "A"}}])

    sleeps = []
    source = make_source(handler, sleeps)
    items = source.search(area_from_ref("relation:1", label="x"), [TagFilter("amenity", "cafe")])
    assert [item.name for item in items] == ["A"]
    assert len(calls) == 3
    assert sleeps[0] == 7.0  # Retry-After
    assert sleeps[1] == 10.0  # backoff for the second attempt
    assert calls[0].headers["user-agent"] == "test"
    assert b"data=" in calls[0].content


def test_client_gives_up_after_retries():
    sleeps = []
    source = make_source(lambda request: httpx.Response(503), sleeps, retries=2)
    with pytest.raises(SourceError, match="HTTP 503"):
        source.search(area_from_ref("relation:1", label="x"), [TagFilter("amenity", "cafe")])
    assert len(sleeps) == 2


def test_bad_request_is_not_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(400, text="syntax error")

    with pytest.raises(SourceError, match="HTTP 400"):
        make_source(handler).search(area_from_ref("relation:1", label="x"), [TagFilter("a", "b")])
    assert len(calls) == 1


def test_runtime_error_remark_is_retried():
    responses = iter([ok([], remark="runtime error: Query timed out"), ok([])])
    sleeps = []
    source = make_source(lambda request: next(responses), sleeps)
    assert source.search(area_from_ref("relation:1", label="x"), [TagFilter("a", "b")]) == []
    assert len(sleeps) == 1


def test_network_errors_are_retried():
    state = {"n": 0}

    def handler(request):
        state["n"] += 1
        if state["n"] == 1:
            raise httpx.ConnectError("boom")
        return ok([])

    assert make_source(handler).search(area_from_ref("relation:1", label="x"), [TagFilter("a", "b")]) == []


def test_duplicate_elements_are_returned_once():
    element = {"type": "node", "id": 1, "lat": 1, "lon": 2, "tags": {"name": "A"}}
    source = make_source(lambda request: ok([element, element]))
    assert len(source.search(area_from_ref("relation:1", label="x"), [TagFilter("a", "b")])) == 1


def place(code="UA46000000000000002", name="Львів", category=CITY, **kwargs):
    return PlaceInfo(id=2, code=code, name=name, level=4, category=category, **kwargs)


def test_resolve_area_by_katotth_prefers_the_boundary():
    def handler(request):
        assert "katotth" in request.content.decode()
        return ok([
            {"type": "node", "id": 9, "lat": 49.8, "lon": 24.0, "tags": {"place": "city"}},
            {"type": "relation", "id": 123, "center": {"lat": 49.84, "lon": 24.03},
             "tags": {"boundary": "administrative"}},
        ])

    area = make_source(handler).resolve_area(place())
    assert (area.kind, area.ref, area.area_id) == ("area", "relation:123", 3_600_000_123)


def test_resolve_area_falls_back_to_a_point_with_radius():
    source = make_source(lambda r: ok([{"type": "node", "id": 9, "lat": 49.8, "lon": 24.0, "tags": {}}]))
    area = source.resolve_area(place(category=VILLAGE))
    assert (area.kind, area.radius_m) == ("around", 1500)


def test_cached_osm_ref_needs_no_request():
    def handler(request):
        raise AssertionError("no request expected")

    area = make_source(handler).resolve_area(place(osm_ref="relation:5"))
    assert area.area_id == 3_600_000_005


def test_resolve_by_unique_name_in_region():
    region = PlaceInfo(id=1, code="UA46000000000000001", name="Львівська", level=1,
                       category=OBLAST, osm_ref="relation:72380")
    queries = []

    def handler(request):
        text = request.content.decode()
        queries.append(text)
        if "katotth" in text:
            return ok([])
        return ok([{"type": "relation", "id": 55, "center": {"lat": 1, "lon": 2}, "tags": {}}])

    area = make_source(handler).resolve_area(place(region=region))
    assert area.ref == "relation:55"
    assert len(queries) == 2


def test_ambiguous_name_is_not_guessed():
    region = PlaceInfo(id=1, code="UA1", name="R", level=1, category=OBLAST, osm_ref="relation:1")

    def handler(request):
        if "katotth" in request.content.decode():
            return ok([])
        return ok([{"type": "node", "id": 1, "lat": 1, "lon": 2, "tags": {}},
                   {"type": "node", "id": 2, "lat": 3, "lon": 4, "tags": {}}])

    assert make_source(handler).resolve_area(place(region=region)) is None

