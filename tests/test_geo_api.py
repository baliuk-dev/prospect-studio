import pytest

from app.core.config import get_settings
from tests.geo_data import (
    ALL,
    CITY_L,
    CITY_V,
    HROM_L,
    HROM_V,
    KYIV,
    KYIV_D,
    OBL_L,
    OBL_V,
    RAION_L,
    RAION_V,
    VILL_B,
    VILL_L,
    VILL_L2,
    VILL_V,
    Sample,
    make_code,
    to_csv_bytes,
)
from app.services.geo.place_types import VILLAGE

PREFIX = VILL_V.name[0].lower()  # first letter of «Вільшана», lower case


def upload(client, content: bytes, name="katottg.csv", **data):
    return client.post(
        "/api/geo/import",
        files={"file": (name, content, "text/csv")},
        data=data,
    )


def error_code(response) -> str:
    return response.json()["error"]["code"]


def children(client, parent_id=None):
    params = {} if parent_id is None else {"parent_id": parent_id}
    response = client.get("/api/geo/children", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def node_id(client, parent_id, sample) -> int:
    return next(item["id"] for item in children(client, parent_id) if item["code"] == sample.code)


def search(client, **params):
    response = client.get("/api/geo/places", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def names(data) -> list[str]:
    return [item["name"] for item in data["items"]]


@pytest.fixture()
def loaded(client):
    response = upload(client, to_csv_bytes(ALL), label="test")
    assert response.status_code == 200, response.text
    return client


def test_stats_before_any_import(client):
    body = client.get("/api/geo/stats").json()
    assert body["loaded"] is False
    assert body["total_active"] == 0
    assert body["last_import"] is None
    assert len(body["by_level"]) == 5


def test_import_report_and_stats(client):
    response = upload(client, to_csv_bytes(ALL), label="test")
    assert response.status_code == 200
    report = response.json()
    assert report["dry_run"] is False
    assert report["filename"] == "katottg.csv"
    assert report["created"] == len(ALL)
    assert report["places_in_file"] == len(ALL)
    assert [item["count"] for item in report["by_level"]] == [3, 2, 3, 6, 1]

    stats = client.get("/api/geo/stats").json()
    assert stats["loaded"] is True
    assert stats["total_active"] == len(ALL)
    assert stats["last_import"]["filename"] == "katottg.csv"
    assert stats["last_import"]["label"] == "test"


def test_dry_run_saves_nothing(client):
    response = upload(client, to_csv_bytes(ALL), dry_run="true")
    assert response.status_code == 200
    report = response.json()
    assert report["dry_run"] is True
    assert report["created"] is None
    assert report["places_in_file"] == len(ALL)
    assert client.get("/api/geo/stats").json()["loaded"] is False


def test_file_name_is_reduced_to_its_base_name(client):
    response = upload(client, to_csv_bytes([OBL_V]), name="../evil.csv")
    assert response.status_code == 200
    assert response.json()["filename"] == "evil.csv"


def test_reimport_with_fewer_objects_deactivates_the_rest(loaded):
    fewer = [sample for sample in ALL if sample.code != VILL_B.code]
    report = upload(loaded, to_csv_bytes(fewer)).json()
    assert report["deactivated"] == 1

    stats = loaded.get("/api/geo/stats").json()
    assert stats["total_active"] == len(ALL) - 1
    assert stats["inactive"] == 1
    assert search(loaded, q=VILL_B.name)["total"] == 0


def test_regions_are_sorted_in_ukrainian_order(loaded):
    assert [item["name"] for item in children(loaded)] == [OBL_V.name, KYIV.name, OBL_L.name]


def test_children_of_a_region_and_of_a_hromada(loaded):
    region_v = node_id(loaded, None, OBL_V)
    assert [item["name"] for item in children(loaded, region_v)] == [RAION_V.name]

    region_l = node_id(loaded, None, OBL_L)
    raion_l = node_id(loaded, region_l, RAION_L)
    hromada_l = node_id(loaded, raion_l, HROM_L)
    # «Іванівка» must come before «Яворів» (plain Unicode order would reverse them).
    assert [item["name"] for item in children(loaded, hromada_l)] == [
        VILL_L.name,
        VILL_L2.name,
        CITY_L.name,
    ]


def test_children_of_unknown_parent(loaded):
    response = loaded.get("/api/geo/children", params={"parent_id": 99999})
    assert response.status_code == 404
    assert error_code(response) == "not_found"


def test_search_puts_prefix_matches_first(loaded):
    data = search(loaded, q=PREFIX)
    assert data["total"] == 6
    assert names(data) == [
        VILL_V.name,
        VILL_L.name,
        CITY_V.name,
        VILL_L2.name,
        KYIV.name,
        CITY_L.name,
    ]


def test_search_pagination(loaded):
    data = search(loaded, q=PREFIX, limit=2, offset=2)
    assert data["total"] == 6
    assert data["limit"] == 2
    assert data["offset"] == 2
    assert names(data) == [CITY_V.name, VILL_L2.name]


def test_search_is_case_insensitive_for_cyrillic(loaded):
    assert names(search(loaded, q=CITY_V.name.upper())) == [CITY_V.name]
    assert names(search(loaded, q=CITY_V.name.lower())) == [CITY_V.name]


def test_special_status_city_is_searchable(loaded):
    data = search(loaded, q=KYIV.name.lower())
    assert names(data) == [KYIV.name]
    assert data["items"][0]["code"] == KYIV.code
    assert data["items"][0]["region_name"] == KYIV.name


def test_hromadas_and_districts_are_not_search_results(loaded):
    assert search(loaded, q=HROM_L.name)["total"] == 0
    assert search(loaded, q=KYIV_D.name)["total"] == 0


def test_search_results_carry_the_place_path(loaded):
    region_v = node_id(loaded, None, OBL_V)
    data = search(loaded, q=VILL_V.name, scope_id=region_v)
    assert data["total"] == 1
    item = data["items"][0]
    assert item["region_name"] == OBL_V.name
    assert item["raion_name"] == RAION_V.name
    assert item["hromada_name"] == HROM_V.name
    assert item["category"] == VILLAGE


def test_same_name_in_two_regions_is_told_apart_by_scope(loaded):
    assert search(loaded, q=VILL_V.name)["total"] == 2
    region_l = node_id(loaded, None, OBL_L)
    data = search(loaded, q=VILL_V.name, scope_id=region_l)
    assert [item["code"] for item in data["items"]] == [VILL_L.code]


def test_search_scope_by_raion_and_hromada(loaded):
    region_v = node_id(loaded, None, OBL_V)
    raion_v = node_id(loaded, region_v, RAION_V)
    assert names(search(loaded, q=VILL_V.name, scope_id=raion_v)) == [VILL_V.name]

    region_l = node_id(loaded, None, OBL_L)
    raion_l = node_id(loaded, region_l, RAION_L)
    hromada_l = node_id(loaded, raion_l, HROM_L)
    data = search(loaded, scope_id=hromada_l)
    assert data["total"] == 3
    assert names(data) == [VILL_L.name, VILL_L2.name, CITY_L.name]


def test_search_with_unknown_scope_and_bad_limit(loaded):
    unknown = loaded.get("/api/geo/places", params={"scope_id": 99999})
    assert unknown.status_code == 404
    bad = loaded.get("/api/geo/places", params={"limit": 0})
    assert bad.status_code == 422
    assert error_code(bad) == "validation_error"


def test_apostrophes_are_unified_in_search(client):
    village = Sample(make_code("05", "02", "001", "005", u="10009"), "Кам\u2019янка", VILLAGE)
    samples = [OBL_V, RAION_V, HROM_V, village]
    assert upload(client, to_csv_bytes(samples)).status_code == 200

    data = search(client, q="кам'янка")
    assert data["total"] == 1
    assert data["items"][0]["name"] == "Кам\u2019янка"


def test_place_detail_has_ancestors(loaded):
    region_v = node_id(loaded, None, OBL_V)
    item = search(loaded, q=VILL_V.name, scope_id=region_v)["items"][0]

    detail = loaded.get(f"/api/geo/places/{item['id']}").json()
    assert detail["code"] == VILL_V.code
    assert [node["name"] for node in detail["ancestors"]] == [
        OBL_V.name,
        RAION_V.name,
        HROM_V.name,
    ]
    assert detail["children_count"] == 0
    assert detail["is_active"] is True


def test_hromada_detail_counts_its_children(loaded):
    region_v = node_id(loaded, None, OBL_V)
    raion_v = node_id(loaded, region_v, RAION_V)
    hromada_v = node_id(loaded, raion_v, HROM_V)
    detail = loaded.get(f"/api/geo/places/{hromada_v}").json()
    assert detail["children_count"] == 2


def test_unknown_place_detail(loaded):
    response = loaded.get("/api/geo/places/99999")
    assert response.status_code == 404
    assert error_code(response) == "not_found"


def test_import_rejects_unsupported_extension(client):
    response = upload(client, b"x", name="data.txt")
    assert response.status_code == 422
    assert error_code(response) == "invalid_file"


def test_import_rejects_empty_file(client):
    response = upload(client, b"")
    assert response.status_code == 422
    assert error_code(response) == "invalid_file"


def test_import_rejects_file_without_katottg_codes(client):
    response = upload(client, "a;b\n1;2\n".encode("utf-8"))
    assert response.status_code == 422
    assert error_code(response) == "invalid_file"


def test_oversized_file_is_rejected(client, monkeypatch):
    monkeypatch.setenv("GEO_MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    response = upload(client, b"x" * (1024 * 1024 + 10))
    assert response.status_code == 413
    assert error_code(response) == "file_too_large"


def test_failed_import_keeps_existing_data(loaded):
    response = upload(loaded, "a;b\n1;2\n".encode("utf-8"))
    assert response.status_code == 422
    assert loaded.get("/api/geo/stats").json()["total_active"] == len(ALL)

