import pytest
from openpyxl import Workbook

from app.core.errors import ValidationAppError
from app.core.text import normalize_search, slugify, uk_sort_key
from app.services.geo.importer import analyze_file
from app.services.geo.place_types import CITY, OBLAST, RAION, VILLAGE
from tests.geo_data import (
    ALL,
    CITY_L,
    CITY_V,
    HROM_V,
    KYIV,
    KYIV_D,
    OBL_L,
    OBL_V,
    RAION_V,
    VILL_L,
    VILL_L2,
    VILL_V,
    Sample,
    make_code,
    to_csv,
    to_rows,
)


def parse_text(tmp_path, text, name="data.csv", encoding="utf-8"):
    path = tmp_path / name
    path.write_bytes(text.encode(encoding))
    return analyze_file(path)


def test_parses_the_level_columns_layout(tmp_path):
    result = parse_text(tmp_path, to_csv(ALL))
    assert len(result.records) == len(ALL)
    record = result.records[VILL_V.code]
    assert (record.level, record.category, record.name) == (4, VILLAGE, VILL_V.name)
    assert result.skipped_rows == 0
    assert result.duplicates == 0
    assert result.level_mismatches == 0
    assert result.hierarchy.orphans == 0


def test_comma_delimiter_and_windows_1251(tmp_path):
    text = to_csv(ALL, delimiter=",")
    result = parse_text(tmp_path, text, encoding="cp1251")
    assert len(result.records) == len(ALL)
    assert result.records[VILL_L2.code].name == VILL_L2.name


def test_parses_xlsx(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    for row in to_rows(ALL):
        sheet.append(row)
    path = tmp_path / "data.xlsx"
    workbook.save(path)

    result = analyze_file(path)
    assert len(result.records) == len(ALL)
    assert result.records[KYIV.code].level == 1
    assert result.records[KYIV_D.code].level == 5


def test_single_code_column_and_english_names(tmp_path):
    text = (
        "Код;Назва;Назва (EN);Категорія\n"
        f"{CITY_V.code};{CITY_V.name};Vinnytsia;{CITY}\n"
    )
    result = parse_text(tmp_path, text)
    record = result.records[CITY_V.code]
    assert record.name == CITY_V.name
    assert record.name_en == "Vinnytsia"
    assert record.category == CITY


def test_latin_category_letters_are_mapped(tmp_path):
    text = (
        "Код;Назва;Категорія\n"
        f"{OBL_V.code};{OBL_V.name};O\n"
        f"{VILL_V.code};{VILL_V.name};C\n"
        f"{CITY_V.code};{CITY_V.name};M\n"
    )
    result = parse_text(tmp_path, text)
    assert result.records[OBL_V.code].category == OBLAST
    assert result.records[VILL_V.code].category == VILLAGE
    assert result.records[CITY_V.code].category == CITY
    assert result.level_mismatches == 0


def test_deepest_code_in_a_row_is_the_object(tmp_path):
    # Layout where every row also lists the codes of all its ancestors.
    text = (
        "Перший рівень;Другий рівень;Третій рівень;Четвертий рівень;Назва;Категорія\n"
        f"{OBL_V.code};;;;{OBL_V.name};{OBLAST}\n"
        f"{OBL_V.code};{RAION_V.code};;;{RAION_V.name};{RAION}\n"
        f"{OBL_V.code};{RAION_V.code};{HROM_V.code};;{HROM_V.name};Н\n"
        f"{OBL_V.code};{RAION_V.code};{HROM_V.code};{CITY_V.code};{CITY_V.name};{CITY}\n"
    )
    result = parse_text(tmp_path, text)
    assert set(result.records) == {OBL_V.code, RAION_V.code, HROM_V.code, CITY_V.code}
    assert result.records[CITY_V.code].level == 4
    assert result.records[CITY_V.code].name == CITY_V.name
    assert result.records[RAION_V.code].name == RAION_V.name


def test_title_and_blank_rows_are_ignored(tmp_path):
    text = "Кодифікатор;;\n;;\n" + to_csv([OBL_V])
    result = parse_text(tmp_path, text)
    assert len(result.records) == 1
    assert result.ignored_rows >= 2  # title + header row have no codes


def test_row_without_a_name_is_skipped(tmp_path):
    text = f"Код;Назва;Категорія\n{OBL_V.code};;{OBLAST}\n{CITY_V.code};{CITY_V.name};{CITY}\n"
    result = parse_text(tmp_path, text)
    assert OBL_V.code not in result.records
    assert result.skipped_rows == 1
    assert result.warnings


def test_duplicate_codes_keep_the_last_row(tmp_path):
    text = (
        "Код;Назва;Категорія\n"
        f"{CITY_V.code};Стара назва;{CITY}\n"
        f"{CITY_V.code};{CITY_V.name};{CITY}\n"
    )
    result = parse_text(tmp_path, text)
    assert result.duplicates == 1
    assert result.records[CITY_V.code].name == CITY_V.name


def test_category_that_does_not_match_the_level_is_reported(tmp_path):
    text = f"Код;Назва;Категорія\n{VILL_V.code};{VILL_V.name};{RAION}\n"
    result = parse_text(tmp_path, text)
    assert result.level_mismatches == 1
    assert VILL_V.code in result.records
    assert result.warnings


def test_file_without_codes_is_rejected(tmp_path):
    with pytest.raises(ValidationAppError):
        parse_text(tmp_path, "a;b\nc;d\n")


def test_unsupported_and_broken_files_are_rejected(tmp_path):
    other = tmp_path / "data.txt"
    other.write_text("x")
    with pytest.raises(ValidationAppError):
        analyze_file(other)

    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"this is not a zip archive")
    with pytest.raises(ValidationAppError):
        analyze_file(broken)


def test_hierarchy_is_resolved_from_codes(tmp_path):
    hierarchy = parse_text(tmp_path, to_csv(ALL)).hierarchy
    assert hierarchy.parents[VILL_V.code] == HROM_V.code
    assert hierarchy.parents[HROM_V.code] == RAION_V.code
    assert hierarchy.parents[RAION_V.code] == OBL_V.code
    assert hierarchy.parents[OBL_V.code] is None
    assert hierarchy.parents[KYIV_D.code] == KYIV.code
    assert hierarchy.regions[VILL_L.code] == OBL_L.code
    assert hierarchy.regions[OBL_L.code] == OBL_L.code
    assert hierarchy.orphans == 0


def test_missing_ancestors_are_counted_as_orphans(tmp_path):
    hromada = Sample(make_code("12", "06", "027", u="40001"), "Софіївська", "Н")
    result = parse_text(tmp_path, to_csv([hromada]))
    assert result.hierarchy.parents[hromada.code] is None
    assert result.hierarchy.orphans == 1
    assert any("батьківського" in warning for warning in result.warnings)


def test_search_normalisation_and_sorting():
    assert normalize_search("  Кам’янка  ") == "кам'янка"
    assert normalize_search("ВІННИЦЯ") == "вінниця"
    # In plain Unicode order «Іванівка» would sort after «Яворів».
    assert uk_sort_key(VILL_L2.name) < uk_sort_key(CITY_L.name)
    assert uk_sort_key("Вільшана") < uk_sort_key("Вінниця")


def test_slugify():
    assert slugify("Тату-салони") == "tatu-saloni"
    assert slugify("Кав'ярні") == "kavyarni"
    assert slugify("!!!") == "category"

