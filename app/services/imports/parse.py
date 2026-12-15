"""Reading an uploaded CSV / XLSX file into a header row and text rows.

- CSV: UTF-8 (with or without BOM) or Windows-1251; the delimiter is detected from the
  first lines (; , tab |).
- XLSX: the first sheet, read-only mode (formulas are read as their cached values:
  nothing is ever evaluated).
- Every cell becomes stripped text; fully empty rows are skipped; the first non-empty
  row is the header.
"""
import csv
import io
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook

from app.core.errors import ValidationAppError
from app.core.text import normalize_search

SUFFIXES = {".csv": "csv", ".xlsx": "xlsx"}
MAX_COLUMNS = 60
MAX_CELL = 2000

# Header synonyms (compared after normalize_search: lower case, ё->е, spaces collapsed).
SYNONYMS: dict[str, tuple[str, ...]] = {
    "name": ("назва", "назва бізнесу", "назва компанії", "компанія", "бізнес", "організація",
             "заклад", "name", "company", "business", "title", "название", "компания"),
    "phone": ("телефон", "телефони", "тел", "номер", "номер телефону", "мобільний", "phone",
              "tel", "mobile", "telephone", "phone number"),
    "email": ("email", "e-mail", "e mail", "пошта", "електронна пошта", "ел пошта", "mail",
              "почта"),
    "website": ("сайт", "вебсайт", "веб-сайт", "website", "web", "url", "site", "www"),
    "city": ("місто", "населений пункт", "нп", "city", "town", "город"),
    "region": ("область", "регіон", "region", "oblast", "state", "область/регіон"),
    "address": ("адреса", "address", "вулиця", "адрес"),
    "category": ("категорія", "ніша", "сфера", "вид діяльності", "category", "niche",
                 "категория"),
    "instagram": ("instagram", "інстаграм", "insta", "ig"),
    "facebook": ("facebook", "фейсбук", "fb"),
    "telegram": ("telegram", "телеграм", "tg"),
    "note": ("нотатка", "примітка", "коментар", "опис", "note", "notes", "comment",
             "comments", "примечание"),
}
_LOOKUP = {normalize_search(word): field for field, words in SYNONYMS.items() for word in words}


def file_kind(filename: str) -> str:
    kind = SUFFIXES.get(Path(filename).suffix.lower())
    if kind is None:
        raise ValidationAppError(
            "Підтримуються файли .csv та .xlsx. Файл .xls збережи в Excel як .xlsx.",
            code="invalid_file")
    return kind


def suggest(header: str) -> Optional[str]:
    key = normalize_search(header).strip(" :*#")
    if key in _LOOKUP:
        return _LOOKUP[key]
    # "Телефон 1", "Phone (mobile)"
    key = re.sub(r"[\d()\[\]]+", " ", key).strip()
    key = re.sub(r"\s+", " ", key)
    return _LOOKUP.get(key)


def suggest_mapping(headers: list[str]) -> dict[str, Optional[str]]:
    """Column index -> field; each field is suggested once (the first matching column)."""
    used: set[str] = set()
    mapping: dict[str, Optional[str]] = {}
    for index, header in enumerate(headers):
        field = suggest(header)
        if field and field not in used:
            used.add(field)
            mapping[str(index)] = field
        else:
            mapping[str(index)] = None
    return mapping


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "так" if value else "ні"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, datetime):
        value = value.strftime("%d.%m.%Y %H:%M") if value.time() != datetime.min.time() \
            else value.strftime("%d.%m.%Y")
    elif isinstance(value, date):
        value = value.strftime("%d.%m.%Y")
    text = str(value).replace("\x00", "").strip()
    return text[:MAX_CELL]


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1251", errors="replace")


def _delimiter(text: str) -> str:
    head = "\n".join(text.splitlines()[:20])
    counts = {delimiter: head.count(delimiter) for delimiter in ";,\t|"}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _csv_rows(path: Path):
    text = _decode(path.read_bytes())
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text))
    try:
        for row in reader:
            yield row
    except csv.Error as exc:
        raise ValidationAppError(f"Не вдалося прочитати CSV: {exc}", code="invalid_file") from exc


def _xlsx_rows(path: Path):
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any parse error = a bad file
        raise ValidationAppError("Не вдалося відкрити файл Excel (.xlsx)",
                                 code="invalid_file") from exc
    try:
        sheet = workbook.worksheets[0] if workbook.worksheets else None
        if sheet is None:
            return
        for row in sheet.iter_rows(values_only=True):
            yield row
    finally:
        workbook.close()


def read_file(path: Path, kind: str, max_rows: int) -> tuple[list[str], list[list[str]]]:
    """(headers, data rows). Every data row has len(headers) cells."""
    rows_iter = _csv_rows(path) if kind == "csv" else _xlsx_rows(path)
    headers: Optional[list[str]] = None
    rows: list[list[str]] = []
    for raw in rows_iter:
        cells = [_cell(value) for value in list(raw)[:MAX_COLUMNS]]
        if not any(cells):
            continue
        if headers is None:
            while cells and not cells[-1]:
                cells.pop()
            headers = [cell or f"Колонка {index + 1}" for index, cell in enumerate(cells)]
            continue
        if len(rows) >= max_rows:
            raise ValidationAppError(
                f"У файлі більше {max_rows} рядків. Розділи його на частини.",
                code="too_many_rows")
        cells = (cells + [""] * len(headers))[: len(headers)]
        if any(cells):
            rows.append(cells)
    if headers is None:
        raise ValidationAppError("Файл порожній: немає рядка із заголовками",
                                 code="invalid_file")
    if not rows:
        raise ValidationAppError("У файлі немає рядків з даними (лише заголовки)",
                                 code="invalid_file")
    return headers, rows
