import pytest
from sqlalchemy import func, select

from app.core.errors import ConflictError
from app.core.text import normalize_search
from app.models import GeoImport, GeoPlace
from app.services.geo import importer
from app.services.geo.importer import analyze_file, apply_import
from tests.geo_data import (
    ALL,
    CITY_V,
    HROM_V,
    KYIV,
    KYIV_D,
    OBL_L,
    OBL_V,
    RAION_V,
    VILL_B,
    VILL_L,
    VILL_V,
    Sample,
    make_code,
    to_csv,
)


def parse(tmp_path, samples):
    path = tmp_path / "data.csv"
    path.write_text(to_csv(samples), encoding="utf-8")
    return analyze_file(path)


def run_import(db, tmp_path, samples, **kwargs):
    return apply_import(db, parse(tmp_path, samples), filename="data.csv", sha256="x", **kwargs)


def place(db, sample) -> GeoPlace:
    return db.scalar(select(GeoPlace).where(GeoPlace.katottg_code == sample.code))


def test_import_creates_the_hierarchy(db, tmp_path):
    run = run_import(db, tmp_path, ALL, label="test")

    assert run.created_count == len(ALL)
    assert run.updated_count == 0
    assert run.label == "test"

    village = place(db, VILL_V)
    hromada = place(db, HROM_V)
    raion = place(db, RAION_V)
    oblast = place(db, OBL_V)
    assert village.parent_id == hromada.id
    assert hromada.parent_id == raion.id
    assert raion.parent_id == oblast.id
    assert oblast.parent_id is None
    assert village.region_id == oblast.id
    assert oblast.region_id == oblast.id
    assert place(db, VILL_L).region_id == place(db, OBL_L).id
    assert place(db, KYIV_D).parent_id == place(db, KYIV).id
    assert village.is_active is True


def test_repeat_import_changes_nothing(db, tmp_path):
    run_import(db, tmp_path, ALL)
    second = run_import(db, tmp_path, ALL)

    assert second.created_count == 0
    assert second.updated_count == 0
    assert second.unchanged_count == len(ALL)
    assert second.deactivated_count == 0
    assert second.reactivated_count == 0
    assert db.scalar(select(func.count(GeoImport.id))) == 2
    assert db.scalar(select(func.count(GeoPlace.id))) == len(ALL)


def test_unchanged_rows_are_not_rewritten(db, tmp_path):
    run_import(db, tmp_path, ALL)
    before = place(db, CITY_V).updated_at

    run_import(db, tmp_path, ALL)
    db.expire_all()

    assert place(db, CITY_V).updated_at == before


def test_changed_name_is_updated(db, tmp_path):
    run_import(db, tmp_path, ALL)

    renamed = Sample(CITY_V.code, "Нова назва", CITY_V.category)
    samples = [renamed if sample.code == CITY_V.code else sample for sample in ALL]
    run = run_import(db, tmp_path, samples)

    assert run.created_count == 0
    assert run.updated_count == 1
    assert run.unchanged_count == len(ALL) - 1
    city = place(db, CITY_V)
    assert city.name == "Нова назва"
    assert city.name_search == normalize_search("Нова назва")


def test_missing_objects_are_deactivated_and_later_reactivated(db, tmp_path):
    run_import(db, tmp_path, ALL)

    without_village = [sample for sample in ALL if sample.code != VILL_B.code]
    second = run_import(db, tmp_path, without_village)
    assert second.deactivated_count == 1
    assert place(db, VILL_B).is_active is False
    assert db.scalar(select(func.count(GeoPlace.id))) == len(ALL)  # nothing is deleted

    third = run_import(db, tmp_path, ALL)
    assert third.created_count == 0
    assert third.reactivated_count == 1
    assert third.updated_count == 1
    assert place(db, VILL_B).is_active is True


def test_import_with_a_much_smaller_file_is_refused(db, tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "SHRINK_GUARD_MIN", 5)
    run_import(db, tmp_path, ALL)

    small = [OBL_V, RAION_V, HROM_V]  # 3 < 50% of 15
    with pytest.raises(ConflictError) as raised:
        run_import(db, tmp_path, small)
    assert raised.value.code == "geo_import_shrink"
    active = db.scalar(select(func.count(GeoPlace.id)).where(GeoPlace.is_active.is_(True)))
    assert active == len(ALL)

    forced = run_import(db, tmp_path, small, force=True)
    assert forced.deactivated_count == len(ALL) - len(small)


def test_concurrent_import_is_refused(db, tmp_path):
    parsed = parse(tmp_path, [OBL_V])
    assert importer._lock.acquire(blocking=False)
    try:
        with pytest.raises(ConflictError):
            apply_import(db, parsed, filename="data.csv", sha256="x")
    finally:
        importer._lock.release()
    assert db.scalar(select(func.count(GeoImport.id))) == 0


def test_import_records_warnings(db, tmp_path):
    orphan = Sample(make_code("12", "06", "027", u="40001"), "Софіївська", "Н")
    run = run_import(db, tmp_path, [orphan])

    assert run.created_count == 1
    assert any("батьківського" in warning for warning in run.warnings)
    assert place(db, orphan).parent_id is None

