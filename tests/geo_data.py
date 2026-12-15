"""Synthetic KATOTTG samples. Codes follow the real structure (UA + 17 digits) but the
unique suffixes are invented; this is not real data."""
from dataclasses import dataclass

from app.services.geo.codes import parse_code
from app.services.geo.place_types import (
    CITY,
    DISTRICT,
    HROMADA,
    OBLAST,
    RAION,
    SPECIAL_CITY,
    VILLAGE,
)


def make_code(o="00", r="00", g="000", p="000", d="00", u="00001") -> str:
    return f"UA{o}{r}{g}{p}{d}{u}"


@dataclass(frozen=True)
class Sample:
    code: str
    name: str
    category: str
    name_en: str = ""


OBL_V = Sample(make_code("05", u="10001"), "Вінницька", OBLAST)
RAION_V = Sample(make_code("05", "02", u="10002"), "Вінницький", RAION)
HROM_V = Sample(make_code("05", "02", "001", u="10003"), "Вінницька міська", HROMADA)
CITY_V = Sample(make_code("05", "02", "001", "001", u="10004"), "Вінниця", CITY)
VILL_V = Sample(make_code("05", "02", "001", "002", u="10005"), "Вільшана", VILLAGE)
HROM_B = Sample(make_code("05", "02", "002", u="10006"), "Березнівська", HROMADA)
VILL_B = Sample(make_code("05", "02", "002", "001", u="10007"), "Березина", VILLAGE)

OBL_L = Sample(make_code("46", u="20001"), "Львівська", OBLAST)
RAION_L = Sample(make_code("46", "01", u="20002"), "Львівський", RAION)
HROM_L = Sample(make_code("46", "01", "001", u="20003"), "Яворівська", HROMADA)
VILL_L = Sample(make_code("46", "01", "001", "001", u="20004"), "Вільшана", VILLAGE)
VILL_L2 = Sample(make_code("46", "01", "001", "002", u="20005"), "Іванівка", VILLAGE)
CITY_L = Sample(make_code("46", "01", "001", "003", u="20006"), "Яворів", CITY)

KYIV = Sample(make_code("80", u="30001"), "Київ", SPECIAL_CITY)
KYIV_D = Sample(make_code("80", d="01", u="30002"), "Голосіївський", DISTRICT)

ALL = [
    OBL_V, RAION_V, HROM_V, CITY_V, VILL_V, HROM_B, VILL_B,
    OBL_L, RAION_L, HROM_L, VILL_L, VILL_L2, CITY_L,
    KYIV, KYIV_D,
]

HEADER = [
    "Перший рівень",
    "Другий рівень",
    "Третій рівень",
    "Четвертий рівень",
    "Додатковий рівень",
    "Назва об'єкта українською мовою",
    "Категорія об'єкта",
]


def to_rows(samples) -> list[list[str]]:
    """Official-like layout: the code sits in the column of its level."""
    rows = [list(HEADER)]
    for sample in samples:
        level = parse_code(sample.code).level
        cells = [""] * 5
        cells[level - 1] = sample.code
        rows.append(cells + [sample.name, sample.category])
    return rows


def to_csv(samples, delimiter=";") -> str:
    return "\n".join(delimiter.join(row) for row in to_rows(samples)) + "\n"


def to_csv_bytes(samples, encoding="utf-8") -> bytes:
    return to_csv(samples).encode(encoding)

