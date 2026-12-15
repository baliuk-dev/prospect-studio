"""Reading KATOTTG files (.csv / .xlsx) into plain rows."""
import csv
import io
from pathlib import Path
from typing import Any, Iterator

from openpyxl import load_workbook

from app.core.errors import ValidationAppError

SUPPORTED_SUFFIXES = (".csv", ".xlsx")


def read_tables(path: Path) -> Iterator[list[list[Any]]]:
    """Yield one table (list of rows) per CSV file or per XLSX sheet."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        yield _read_csv(path)
    elif suffix == ".xlsx":
        yield from _read_xlsx(path)
    else:
        raise ValidationAppError(
            "Підтримуються лише файли .xlsx та .csv. Файл .xls збережи як .xlsx.",
            code="invalid_file",
        )


def _detect_delimiter(text: str) -> str:
    head = "\n".join(text.splitlines()[:20])
    counts = {delimiter: head.count(delimiter) for delimiter in ";,\t|"}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ";"


def _read_csv(path: Path) -> list[list[Any]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1251", errors="replace")
    delimiter = _detect_delimiter(text)
    return [list(row) for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)]


def _read_xlsx(path: Path) -> Iterator[list[list[Any]]]:
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any parser failure means an unreadable file
        raise ValidationAppError(
            "Не вдалося прочитати XLSX-файл. Файл пошкоджений або це не XLSX.",
            code="invalid_file",
        ) from exc
    try:
        for sheet in workbook.worksheets:
            yield [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()

