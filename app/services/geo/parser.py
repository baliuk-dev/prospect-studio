"""Turning raw table rows into KATOTTG records and a resolved hierarchy.

The layout of the official file is not assumed: the object's code is found by
its pattern (the deepest code in a row wins), the name and category columns are
found by their headers, with a per-row heuristic as a fallback.
"""
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from app.core.errors import ValidationAppError
from app.core.text import clean_text, normalize_search, uk_sort_key
from app.services.geo.codes import CODE_RE, ancestor_keys, parse_code, region_key
from app.services.geo.place_types import EXPECTED_LEVEL, normalize_place_type

MAX_WARNINGS = 30
HEADER_SCAN_ROWS = 50
_EN_MARKER = re.compile(r"\ben\b|англ|english|\beng\b")


@dataclass(frozen=True)
class GeoRecord:
    code: str
    level: int
    key: str
    category: Optional[str]
    name: str
    name_en: str
    name_search: str
    name_sort: str


@dataclass
class HierarchyInfo:
    parents: dict[str, Optional[str]] = field(default_factory=dict)
    regions: dict[str, Optional[str]] = field(default_factory=dict)
    orphans: int = 0
    key_conflicts: int = 0


@dataclass
class ParseResult:
    records: dict[str, GeoRecord] = field(default_factory=dict)
    rows_read: int = 0
    ignored_rows: int = 0
    skipped_rows: int = 0
    duplicates: int = 0
    level_mismatches: int = 0
    warnings: list[str] = field(default_factory=list)
    suppressed_warnings: int = 0
    hierarchy: HierarchyInfo = field(default_factory=HierarchyInfo)

    def warn(self, message: str) -> None:
        if len(self.warnings) < MAX_WARNINGS:
            self.warnings.append(message)
        else:
            self.suppressed_warnings += 1

    def report_warnings(self) -> list[str]:
        if self.suppressed_warnings:
            return [*self.warnings, f"…і ще попереджень: {self.suppressed_warnings}"]
        return list(self.warnings)


@dataclass
class Columns:
    name: Optional[int] = None
    name_en: Optional[int] = None
    category: Optional[int] = None


def detect_columns(rows: list[list[Any]]) -> Columns:
    for row in rows[:HEADER_SCAN_ROWS]:
        cells = [clean_text(cell).lower() for cell in row]
        if not any(("назва" in cell) or ("категор" in cell) for cell in cells):
            continue
        columns = Columns()
        for index, cell in enumerate(cells):
            if "назва" in cell:
                if _EN_MARKER.search(cell):
                    if columns.name_en is None:
                        columns.name_en = index
                elif "категор" not in cell and columns.name is None:
                    columns.name = index
            elif "категор" in cell and columns.category is None:
                columns.category = index
        return columns
    return Columns()


def _cell(cells: list[str], index: Optional[int]) -> str:
    if index is None or index >= len(cells):
        return ""
    return cells[index]


def _find_category(cells: list[str], columns: Columns) -> Optional[str]:
    category = normalize_place_type(_cell(cells, columns.category))
    if category is not None:
        return category
    for cell in reversed(cells):
        category = normalize_place_type(cell)
        if category is not None:
            return category
    return None


def _find_name(cells: list[str], columns: Columns) -> str:
    if columns.name is not None:
        return _cell(cells, columns.name)
    for index, cell in enumerate(cells):
        if not cell or index == columns.name_en:
            continue
        if CODE_RE.match(cell.upper()):
            continue
        if normalize_place_type(cell) is not None:
            continue
        if not any(char.isalpha() for char in cell):
            continue
        return cell
    return ""


def _parse_row(result: ParseResult, cells: list[str], columns: Columns) -> None:
    codes = [item for item in (parse_code(cell) for cell in cells) if item is not None]
    if not codes:
        result.ignored_rows += 1
        return

    # The deepest code in the row is the object itself (ties: the last one).
    parsed = max(reversed(codes), key=lambda item: item.level)
    category = _find_category(cells, columns)
    name = _find_name(cells, columns)[:255]

    if not name:
        result.skipped_rows += 1
        result.warn(f"Рядок із кодом {parsed.code} без назви пропущено")
        return

    expected = EXPECTED_LEVEL.get(category) if category else None
    if expected is not None and expected != parsed.level:
        result.level_mismatches += 1
        result.warn(
            f"{parsed.code} «{name}»: категорія {category} не відповідає рівню {parsed.level} за кодом"
        )

    if parsed.code in result.records:
        result.duplicates += 1
        result.warn(f"Код {parsed.code} зустрівся повторно, залишено останній запис")

    result.records[parsed.code] = GeoRecord(
        code=parsed.code,
        level=parsed.level,
        key=parsed.key,
        category=category,
        name=name,
        name_en=_cell(cells, columns.name_en)[:255],
        name_search=normalize_search(name),
        name_sort=uk_sort_key(name),
    )


def resolve_hierarchy(records: dict[str, GeoRecord]) -> HierarchyInfo:
    info = HierarchyInfo()
    by_key: dict[str, str] = {}
    for code, record in records.items():
        if record.key in by_key and by_key[record.key] != code:
            info.key_conflicts += 1
        else:
            by_key[record.key] = code

    for code, record in records.items():
        parent: Optional[str] = None
        for key in ancestor_keys(record.key):
            if key in by_key:
                parent = by_key[key]
                break
        info.parents[code] = parent

        if record.level == 1:
            info.regions[code] = code
        else:
            info.regions[code] = by_key.get(region_key(record.key))
            if parent is None:
                info.orphans += 1
    return info


def parse_tables(tables: Iterable[list[list[Any]]]) -> ParseResult:
    result = ParseResult()
    for rows in tables:
        columns = detect_columns(rows)
        for row in rows:
            cells = [clean_text(cell) for cell in row]
            if not any(cells):
                continue
            result.rows_read += 1
            _parse_row(result, cells, columns)

    if not result.records:
        raise ValidationAppError(
            "У файлі не знайдено жодного коду КАТОТТГ (формат UA і 17 цифр). "
            "Перевір, що це файл Кодифікатора, а не інший довідник.",
            code="invalid_file",
        )

    result.hierarchy = resolve_hierarchy(result.records)
    if result.hierarchy.orphans:
        result.warn(f"Об'єктів без батьківського рівня у файлі: {result.hierarchy.orphans}")
    if result.hierarchy.key_conflicts:
        result.warn(f"Різні коди з однаковим ключем ієрархії: {result.hierarchy.key_conflicts}")
    return result

