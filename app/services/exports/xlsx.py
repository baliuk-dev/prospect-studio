"""Safe, streaming .xlsx writing on top of openpyxl's write-only mode.

- rows are written as they come (write_only): a large export does not keep the
  workbook in memory;
- user data is always written as text cells: openpyxl would turn a string that starts
  with "=" into a formula, so such values get an explicit string type. Values starting
  with = + - @ (or a tab / line break, or their full-width forms) also get Excel's
  "quote prefix" style: Excel and LibreOffice show the value unchanged and keep it as
  text even when the cell is edited (protection from formula / DDE injection);
- phone numbers stay text exactly as stored (+380..., never a number);
- characters that XML cannot store are removed; a value longer than Excel's cell limit
  (32 767 characters) is cut with a visible marker (only joined notes can be that long);
- hyperlinks only for http(s) URLs without spaces or control characters.

Stage 12.3 (speed): a cell is first described as a small tuple (type, value, style id,
link) - styles are registered once per combination instead of per cell. With openpyxl
3.1 the rows of a sheet are then written as ready XML straight into openpyxl's worksheet
part (FastWorksheet), and hyperlinks / their relationships are streamed as well; every
other part of the file (styles, views, column widths, autofilter, workbook) is still
written by openpyxl. The XML is the same openpyxl writes (inline strings, numbers, the
same style ids). With any other openpyxl version the cells go through openpyxl's own
write-only cells (the reference path, also used by the tests to compare both).
"""
import math
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

import openpyxl
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import to_excel

try:  # the fast row writer relies on openpyxl 3.1 internals (checked by the tests)
    from openpyxl.packaging.relationship import get_rels_path
    from openpyxl.worksheet._write_only import WriteOnlyWorksheet
    from openpyxl.worksheet._writer import WorksheetWriter
    from openpyxl.writer.excel import ExcelWriter
    from openpyxl.xml.constants import PKG_REL_NS, REL_NS, SHEET_MAIN_NS
    from openpyxl.xml.functions import tostring

    FAST_WRITER = openpyxl.__version__.startswith("3.1.")
except ImportError:  # pragma: no cover - another openpyxl layout
    FAST_WRITER = False

MAX_CELL_CHARS = 32767
MAX_URL_CHARS = 2000
TRUNCATED = " …[обрізано: обмеження Excel 32 767 символів]"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")
DATE_TIME_FORMAT = "DD.MM.YYYY HH:MM"
DATE_FORMAT = "DD.MM.YYYY"
NUMBER_FORMATS = {"float": "0.00", "percent": "0%", "coord": "0.000000"}
# openpyxl's ILLEGAL_CHARACTERS_RE (control characters) plus lone surrogates and
# U+FFFE / U+FFFF: XML cannot store them (Excel would refuse the file).
NOT_XML_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
FORMULA_START = frozenset(FORMULA_PREFIXES)

HEADER_FONT = Font(bold=True, color="1F2937")
HEADER_FILL = PatternFill("solid", fgColor="E5E7EB")
HEADER_BORDER = Border(bottom=Side(style="thin", color="9CA3AF"))
HEADER_ALIGN = Alignment(vertical="center", wrap_text=True)
TITLE_FONT = Font(bold=True, size=13, color="111827")
SECTION_FONT = Font(bold=True, color="111827")
LINK_FONT = Font(color="0563C1", underline="single")

# Light fills that read well on Excel's white background.
FILLS = {
    "green": PatternFill("solid", fgColor="DCFCE7"),
    "teal": PatternFill("solid", fgColor="CCFBF1"),
    "blue": PatternFill("solid", fgColor="E0E7FF"),
    "amber": PatternFill("solid", fgColor="FEF3C7"),
    "red": PatternFill("solid", fgColor="FEE2E2"),
    "gray": PatternFill("solid", fgColor="F3F4F6"),
}
FONTS = {"header": HEADER_FONT, "title": TITLE_FONT, "section": SECTION_FONT,
         "link": LINK_FONT}
STYLE_FILLS = {**FILLS, "header": HEADER_FILL}


def clean_text(value: Any) -> str:
    text = value if value.__class__ is str else str(value)
    if NOT_XML_RE.search(text):
        text = NOT_XML_RE.sub("", text)
    if len(text) > MAX_CELL_CHARS:
        text = text[: MAX_CELL_CHARS - len(TRUNCATED)] + TRUNCATED
    return text


def is_formula_like(text: str) -> bool:
    """Starts with = + - @ (or a tab / line break, full-width forms), also after spaces."""
    first = text[:1]
    if first in FORMULA_START:
        return True
    return first.isspace() and text.lstrip()[:1] in FORMULA_START


def safe_url(value: Optional[str]) -> Optional[str]:
    """The URL when it can be a clickable link (http/https only), otherwise None."""
    if not value or len(value) > MAX_URL_CHARS:
        return None
    text = value.strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in text) or '"' in text:
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    return text


def _escape(text: str) -> str:
    """XML text content, escaped as lxml / libxml2 does it."""
    if "&" in text:
        text = text.replace("&", "&amp;")
    if "<" in text:
        text = text.replace("<", "&lt;")
    if ">" in text:
        text = text.replace(">", "&gt;")
    if "\r" in text:
        text = text.replace("\r", "&#13;")
    return text


def _escape_attr(text: str) -> str:
    return _escape(text).replace('"', "&quot;")


@dataclass(frozen=True)
class Column:
    header: str
    width: float = 16
    kind: str = "text"  # text | int | float | percent | datetime | date | url | coord


# A cell: (type, value, style id, link). type "s" - text (value: cleaned str), "n" - a
# number (int / float; dates are already Excel serial numbers). style 0 - no style.
CellSpec = tuple


if FAST_WRITER:
    class _RawWorksheetWriter(WorksheetWriter):
        """openpyxl's worksheet writer whose stream also takes ready XML (rows, links).

        The parts openpyxl builds (sheet properties, views, columns, autofilter,
        margins...) are serialized exactly as openpyxl's own stream does."""

        def get_stream(self):
            with open(self.out, "wb", buffering=1 << 20) as out:
                out.write(f'<worksheet xmlns="{SHEET_MAIN_NS}">'.encode())
                try:
                    while True:
                        el = (yield)
                        if el is True:
                            yield out
                        elif el is None:
                            continue
                        else:
                            out.write(tostring(el))
                except GeneratorExit:
                    pass
                out.write(b"</worksheet>")

        def write_rows(self):  # a sheet nothing was appended to
            out = self.xf.send(True)
            out.write(b"<sheetData/>")
            self.xf.send(None)

        def write_hyperlinks(self):
            links = self.ws.raw_links
            if not links:
                return
            out = self.xf.send(True)
            out.write(b"<hyperlinks>")
            first = len(self._rels) + 1
            for number, (ref, _) in enumerate(links, first):  # as openpyxl writes them
                out.write(f'<hyperlink xmlns:r="{REL_NS}" ref="{ref}" r:id="rId{number}"/>'
                          .encode())
            out.write(b"</hyperlinks>")
            self.xf.send(None)

    class FastWorksheet(WriteOnlyWorksheet):
        """A write-only worksheet whose rows are lists of CellSpec written as XML."""

        def __init__(self, parent, title):
            super().__init__(parent, title)
            self.raw_links: list[tuple[str, str]] = []  # (cell, URL), small tuples
            self.row_count = 0
            self._letters: list[str] = []
            self._out = None

        def _get_writer(self):
            if self._writer is None:
                self._writer = _RawWorksheetWriter(self)
                self._writer.write_top()

        def letters(self, count: int) -> list[str]:
            letters = self._letters
            while len(letters) < count:
                letters.append(get_column_letter(len(letters) + 1))
            return letters

        def cell_xml(self, spec: CellSpec, ref: str) -> str:
            kind, value, style, link = spec
            s = f' s="{style}"' if style else ""
            if link:
                self.raw_links.append((ref, link))
            if kind == "s":
                space = ' xml:space="preserve"' if value != value.strip() else ""
                return (f'<c r="{ref}"{s} t="inlineStr"><is><t{space}>{_escape(value)}'
                        "</t></is></c>")
            return f'<c r="{ref}"{s} t="n"><v>{value:.16g}</v></c>'

        def _row_xml(self, row: list, number: int) -> bytes:
            r = str(number)
            if not row:
                return f'<row r="{r}"/>'.encode()
            letters = self.letters(len(row))
            cells = "".join(self.cell_xml(spec, letters[index] + r)
                            for index, spec in enumerate(row) if spec is not None)
            return f'<row r="{r}">{cells}</row>'.encode()

        def _write_rows(self):
            try:
                out = self._writer.xf.send(True)
            except StopIteration:
                self._already_saved()
            out.write(b"<sheetData>")
            self._out = out
            try:
                while True:
                    row = (yield)
                    self.row_count += 1
                    out.write(self._row_xml(row, self.row_count))
            except GeneratorExit:
                pass
            self._out = None
            if out.closed:  # discarded after a failure
                return
            out.write(b"</sheetData>")
            self._writer.xf.send(None)

        def append_xml(self, build) -> None:
            """Write one row made by build(row number) -> bytes."""
            if self._rows is None:
                self._get_writer()
                self._rows = self._write_rows()
                next(self._rows)
            self.row_count += 1
            self._out.write(build(self.row_count))

    class _ExcelWriter(ExcelWriter):
        """Writes the hyperlink relationships of a FastWorksheet as a stream too, and
        reports the saving sheet by sheet."""

        progress: Optional[Callable[[int, int], None]] = None

        def write_worksheet(self, ws):
            if self.progress is not None:
                sheets = self.workbook.worksheets
                self.progress(sheets.index(ws), len(sheets))
            super().write_worksheet(ws)
            links = getattr(ws, "raw_links", None)
            if not links:
                return
            rels = list(ws._rels)
            path = ws._writer.out + ".rels"
            try:
                with open(path, "wb", buffering=1 << 20) as out:
                    out.write(f'<Relationships xmlns="{PKG_REL_NS}">'.encode())
                    for rel in rels:
                        out.write(tostring(rel.to_tree()))
                    kind = f"{REL_NS}/hyperlink"
                    for number, (_, target) in enumerate(links, len(rels) + 1):
                        out.write(f'<Relationship Id="rId{number}" Type="{kind}" '
                                  f'Target="{_escape_attr(target)}" '
                                  'TargetMode="External"/>'.encode())
                    out.write(b"</Relationships>")
                self._archive.write(path, get_rels_path(ws.path)[1:])
            finally:
                os.remove(path)
            ws._rels.clear()  # already in the archive
            ws.raw_links = []


class Sheet:
    """One worksheet: header row (bold, frozen, autofilter), then streamed rows."""

    def __init__(self, book: "Book", title: str, columns: list[Column], *,
                 autofilter: bool = True) -> None:
        self.book = book
        self.ws = book.new_worksheet(title)
        self.columns = columns
        self.kinds = [column.kind for column in columns]
        self.rows = 0
        self.autofilter = autofilter
        for index, column in enumerate(columns, start=1):
            self.ws.column_dimensions[get_column_letter(index)].width = column.width
        if columns:
            self.ws.freeze_panes = "A2"
            header = book.style(font="header", fill="header", border="header", align="header")
            book.write(self.ws, [("s", clean_text(column.header), header, None)
                                 for column in columns])

    def append(self, values: list, fills: Optional[dict[int, str]] = None) -> None:
        """values follow self.columns; fills: column index -> FILLS key."""
        if len(values) != len(self.kinds):
            raise ValueError(f"{len(values)} values for {len(self.kinds)} columns")
        if self.book.fast:
            self.ws.append_xml(lambda number: self.book.row_xml(self.ws, values, self.kinds,
                                                                fills, number))
            self.rows += 1
            return
        cell = self.book.cell
        if fills:
            row = [cell(value, kind, fills.get(index))
                   for index, (value, kind) in enumerate(zip(values, self.kinds))]
        else:
            row = [cell(value, kind) for value, kind in zip(values, self.kinds)]
        self.book.write(self.ws, row)
        self.rows += 1

    def close(self) -> None:
        if self.autofilter and self.columns:
            last = get_column_letter(len(self.columns))
            self.ws.auto_filter.ref = f"A1:{last}{self.rows + 1}"


class KeyValueSheet:
    """A free-form sheet (summary / parameters): title, sections and label-value rows."""

    def __init__(self, book: "Book", title: str, widths: tuple[float, ...] = (44, 22, 14)):
        self.book = book
        self.ws = book.new_worksheet(title)
        for index, width in enumerate(widths, start=1):
            self.ws.column_dimensions[get_column_letter(index)].width = width

    def title(self, text: str) -> None:
        self.book.write(self.ws, [("s", clean_text(text), self.book.style(font="title"),
                                   None)])

    def section(self, *headers: str) -> None:
        self.book.write(self.ws, [])
        style = self.book.style(font="section", fill="header", border="header")
        self.book.write(self.ws, [("s", clean_text(text), style, None) for text in headers])

    def row(self, *values, kinds: tuple[str, ...] = ()) -> None:
        cells = []
        for index, value in enumerate(values):
            kind = kinds[index] if index < len(kinds) else "auto"
            cells.append(self.book.cell(value, kind))
        self.book.write(self.ws, cells)

    def close(self) -> None:
        return None


class Book:
    def __init__(self, *, fast: Optional[bool] = None) -> None:
        self.wb = Workbook(write_only=True)
        self.fast = FAST_WRITER if fast is None else (fast and FAST_WRITER)
        self.sheets: list = []
        self._styles: dict[tuple, int] = {}
        self._style_parts: dict[int, dict] = {0: {}}
        self._epoch = self.wb.epoch

    def new_worksheet(self, title: str):
        if not self.fast:
            return self.wb.create_sheet(title=title)
        ws = FastWorksheet(parent=self.wb, title=title)
        self.wb._add_sheet(ws)
        return ws

    def sheet(self, title: str, columns: list[Column], **kwargs) -> Sheet:
        sheet = Sheet(self, title, columns, **kwargs)
        self.sheets.append(sheet)
        return sheet

    def key_value(self, title: str, **kwargs) -> KeyValueSheet:
        sheet = KeyValueSheet(self, title, **kwargs)
        self.sheets.append(sheet)
        return sheet

    # ----- styles -----
    def style(self, *, font: Optional[str] = None, fill: Optional[str] = None,
              border: Optional[str] = None, align: Optional[str] = None,
              number_format: Optional[str] = None, quote: bool = False) -> int:
        """The workbook style id of a combination (registered once, then cached)."""
        key = (font, fill, border, align, number_format, quote)
        found = self._styles.get(key)
        if found is not None:
            return found
        parts: dict = {}
        if font:
            parts["font"] = FONTS[font]
        if fill:
            parts["fill"] = STYLE_FILLS[fill]
        if border:
            parts["border"] = HEADER_BORDER
        if align:
            parts["alignment"] = HEADER_ALIGN
        if number_format:
            parts["number_format"] = number_format
        if quote:
            parts["quotePrefix"] = True
        style_id = 0
        if parts:
            if not self.wb.worksheets:
                raise RuntimeError("a style needs a worksheet of the book")
            template = WriteOnlyCell(self.wb.worksheets[0])
            for name, value in parts.items():
                setattr(template, name, value)
            style_id = template.style_id if template.has_style else 0
            self._style_parts[style_id] = parts
        self._styles[key] = style_id
        return style_id

    # ----- cells -----
    def text_cell(self, value: Any, fill: Optional[str] = None, *,
                  link: Optional[str] = None) -> Optional[CellSpec]:
        text = clean_text(value)
        if not text:
            return None
        quote = is_formula_like(text)  # never a formula, whatever the text starts with
        font = "link" if link else None
        style = self.style(font=font, fill=fill, quote=quote) if (fill or quote or link) else 0
        return ("s", text, style, link)

    def _number(self, value, fill: Optional[str], number_format: Optional[str]):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        style = self.style(fill=fill, number_format=number_format) \
            if (fill or number_format) else 0
        return ("n", value, style, None)

    def cell(self, value: Any, kind: str = "text",
             fill: Optional[str] = None) -> Optional[CellSpec]:
        if value is None or value == "":
            return None
        if kind == "text":
            return self.text_cell(value, fill)
        if kind == "auto":
            if isinstance(value, bool):
                kind = "text"
                value = "Так" if value else "Ні"
            elif isinstance(value, (int, float)):
                kind = "int" if isinstance(value, int) else "float"
            elif isinstance(value, datetime):
                kind = "datetime"
            elif isinstance(value, date):
                kind = "date"
            else:
                kind = "text"
        if kind in ("int", "float", "percent", "coord"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return self.text_cell(value, fill)
            return self._number(value, fill, NUMBER_FORMATS.get(kind))
        if kind == "datetime" and isinstance(value, datetime):
            serial = to_excel(value.replace(tzinfo=None), self._epoch)
            return self._number(serial, fill, DATE_TIME_FORMAT)
        if kind == "date" and isinstance(value, date):
            if isinstance(value, datetime):
                value = value.replace(tzinfo=None)
            return self._number(to_excel(value, self._epoch), fill, DATE_FORMAT)
        if kind == "url":
            return self.text_cell(value, fill, link=safe_url(str(value)))
        return self.text_cell(value, fill)

    # ----- rows -----
    def row_xml(self, ws, values: list, kinds: list[str], fills: Optional[dict],
                number: int) -> bytes:
        """One data row as XML (fast path): plain text and whole numbers without a fill
        are encoded right here, every other cell through cell()."""
        r = str(number)
        letters = ws.letters(len(values))
        parts = [f'<row r="{r}">']
        add = parts.append
        for index, value in enumerate(values):
            if value is None or value == "":
                continue
            kind = kinds[index]
            fill = fills.get(index) if fills else None
            if fill is None:
                cls = value.__class__
                if kind == "text" and cls is str:
                    text = clean_text(value)
                    if not text:
                        continue
                    s = f' s="{self.style(quote=True)}"' if is_formula_like(text) else ""
                    space = ' xml:space="preserve"' if text != text.strip() else ""
                    add(f'<c r="{letters[index]}{r}"{s} t="inlineStr"><is><t{space}>'
                        f"{_escape(text)}</t></is></c>")
                    continue
                if kind == "int" and cls is int:
                    add(f'<c r="{letters[index]}{r}" t="n"><v>{value:.16g}</v></c>')
                    continue
            spec = self.cell(value, kind, fill)
            if spec is not None:
                add(ws.cell_xml(spec, letters[index] + r))
        add("</row>")
        return "".join(parts).encode()

    def write(self, ws, row: list) -> None:
        if self.fast:
            ws.append(row)
            return
        ws.append([None if spec is None else self._openpyxl_cell(ws, spec) for spec in row])

    def _openpyxl_cell(self, ws, spec: CellSpec) -> WriteOnlyCell:
        """The reference path: openpyxl's own write-only cell for a CellSpec."""
        kind, value, style, link = spec
        cell = WriteOnlyCell(ws, value=value)
        if kind == "s":
            cell.data_type = "s"  # never a formula / an error code
        for name, part in self._style_parts[style].items():
            setattr(cell, name, part)
        if link:
            cell.hyperlink = link
        return cell

    def save(self, target, progress: Optional[Callable[[int, int], None]] = None) -> None:
        """progress(sheets saved, sheets) - before each sheet goes into the file."""
        for sheet in self.sheets:
            sheet.close()
        if not self.sheets:  # an empty workbook is not a valid file
            self.new_worksheet("Аркуш")
        if not self.fast:
            if progress is not None:
                progress(0, len(self.wb.worksheets))
            self.wb.save(target)
            return
        # openpyxl's save_workbook with the writer that streams hyperlink relationships
        archive = ZipFile(target, "w", ZIP_DEFLATED, allowZip64=True)
        self.wb.properties.modified = datetime.now(tz=timezone.utc).replace(tzinfo=None)
        writer = _ExcelWriter(self.wb, archive)
        writer.progress = progress
        try:
            writer.save()
        except BaseException:
            archive.close()  # no open handle left on the partial file (Windows)
            raise

    def discard(self) -> None:
        """After a failure: close and delete the sheets' temporary files now."""
        for ws in self.wb.worksheets:
            writer = getattr(ws, "_writer", None)
            if writer is None:
                continue
            try:
                if ws._rows is not None:
                    ws._rows.close()
                writer.close()
                if os.path.exists(writer.out):
                    writer.cleanup()
            except Exception:  # pragma: no cover - best effort
                pass
