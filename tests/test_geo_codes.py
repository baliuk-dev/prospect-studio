from app.services.geo.codes import ancestor_keys, parse_code, region_key
from app.services.geo.place_types import (
    CITY,
    HROMADA,
    VILLAGE,
    normalize_place_type,
    place_type_label,
)
from tests.geo_data import make_code


def test_levels_are_derived_from_the_code():
    assert parse_code(make_code("05")).level == 1
    assert parse_code(make_code("05", "02")).level == 2
    assert parse_code(make_code("05", "02", "001")).level == 3
    assert parse_code(make_code("05", "02", "001", "002")).level == 4
    assert parse_code(make_code("05", "02", "001", "002", "01")).level == 5
    assert parse_code(make_code("80", d="01")).level == 5


def test_key_is_the_first_twelve_digits():
    parsed = parse_code(make_code("05", "02", "001", "002", u="10005"))
    assert parsed.key == "050200100200"


def test_lowercase_prefix_is_accepted():
    code = make_code("05", u="10001")
    assert parse_code(code.lower()).code == code


def test_garbage_is_rejected():
    assert parse_code("") is None
    assert parse_code(None) is None
    assert parse_code("UA123") is None
    assert parse_code("UA0500000000001023") is None  # 16 digits after UA
    assert parse_code("XX05000000000010236") is None
    assert parse_code(make_code()) is None  # all level segments are zero


def test_ancestor_keys_nearest_first():
    key = parse_code(make_code("05", "02", "001", "002")).key
    assert ancestor_keys(key) == ["050200100000", "050200000000", "050000000000"]


def test_ancestor_keys_skip_empty_segments():
    key = parse_code(make_code("80", d="01")).key
    assert ancestor_keys(key) == ["800000000000"]
    assert ancestor_keys("050000000000") == []


def test_region_key():
    assert region_key("050200100200") == "050000000000"


def test_place_type_accepts_latin_lookalikes():
    assert normalize_place_type("C") == VILLAGE
    assert normalize_place_type("m") == CITY
    assert normalize_place_type("H") == HROMADA
    assert normalize_place_type(VILLAGE) == VILLAGE


def test_place_type_rejects_other_values():
    assert normalize_place_type("") is None
    assert normalize_place_type(None) is None
    assert normalize_place_type("Село") is None
    assert normalize_place_type("Z") is None


def test_place_type_label():
    assert place_type_label(VILLAGE) == "Село"
    assert place_type_label(None) == "—"

