"""Safe streaming .xlsx writer (stage 8): text cells, formula injection, limits, links."""
import io
import zipfile
from datetime import date, datetime, timedelta, timezone

import openpyxl

from app.services.exports.xlsx import (
    MAX_CELL_CHARS,
    TRUNCATED,
    Book,
    Column,
    clean_text,
    is_formula_like,
    safe_url,
)

DANGEROUS = ["=1+1", '=HYPERLINK("http://evil","x")', "+380671234567", "-5+3", "@SUM(A1)",
             "\t=1", "\r=1", "\n=1", "＝1+1", " =1+1", "=cmd|' /C calc'!A0"]


def save(book: Book) -> bytes:
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def sheet_xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return "".join(archive.read(name).decode() for name in archive.namelist()
                       if name.startswith("xl/worksheets/sheet"))


def test_formula_like_text_stays_text():
    book = Book()
    sheet = book.sheet("Дані", [Column("Значення", 30), Column("Посилання", 30, "url")])
    for value in DANGEROUS:
        sheet.append([value, value])
    data = save(book)

    xml = sheet_xml(data)
    assert "<f>" not in xml and "<f " not in xml  # not a single formula in the file
    ws = openpyxl.load_workbook(io.BytesIO(data))["Дані"]
    for row, value in enumerate(DANGEROUS, start=2):
        cell = ws.cell(row=row, column=1)
        assert cell.value == value.replace("\r", "\n") or cell.value == value
        assert cell.data_type == "s"
        assert cell.quotePrefix is True  # Excel keeps it text even after editing
        link = ws.cell(row=row, column=2)
        assert link.hyperlink is None  # only http(s) URLs become links


def test_plain_text_has_no_quote_prefix_and_phone_is_text():
    book = Book()
    sheet = book.sheet("Дані", [Column("Назва"), Column("Телефон"), Column("ID", 8, "int")])
    sheet.append(["Кав'ярня «Ранок»", "0671234567", 7])
    ws = openpyxl.load_workbook(io.BytesIO(save(book)))["Дані"]
    assert ws["A2"].value == "Кав'ярня «Ранок»" and ws["A2"].quotePrefix is False
    assert ws["B2"].value == "0671234567" and ws["B2"].data_type == "s"  # leading 0 kept
    assert ws["C2"].value == 7 and ws["C2"].data_type == "n"


def test_header_style_freeze_and_autofilter():
    book = Book()
    sheet = book.sheet("Ліди", [Column("ID", 8, "int"), Column("Назва", 30)])
    sheet.append([1, "А"])
    sheet.append([2, "Б"])
    ws = openpyxl.load_workbook(io.BytesIO(save(book)))["Ліди"]
    assert ws["A1"].font.bold is True
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:B3"
    assert ws.column_dimensions["B"].width == 30


def test_illegal_characters_and_cell_limit():
    assert clean_text("a\x00b\x07c\x1f") == "abc"
    long = "я" * (MAX_CELL_CHARS + 500)
    cut = clean_text(long)
    assert len(cut) == MAX_CELL_CHARS and cut.endswith(TRUNCATED)
    book = Book()
    sheet = book.sheet("Дані", [Column("Текст")])
    sheet.append([long])
    sheet.append(["ok\x0bok"])
    ws = openpyxl.load_workbook(io.BytesIO(save(book)))["Дані"]
    assert len(ws["A2"].value) == MAX_CELL_CHARS
    assert ws["A3"].value == "okok"


def test_numbers_dates_percent_and_empty_values():
    book = Book()
    sheet = book.sheet("Дані", [Column("Ціле", kind="int"), Column("Частка", kind="percent"),
                                Column("Коли", kind="datetime"), Column("День", kind="date"),
                                Column("Порожнє"), Column("Число як текст", kind="int")])
    moment = datetime(2026, 3, 10, 9, 30, tzinfo=timezone(timedelta(hours=2)))
    sheet.append([5, 0.25, moment, date(2026, 3, 10), None, "n/a"])
    sheet.append([0, None, None, None, "", None])
    ws = openpyxl.load_workbook(io.BytesIO(save(book)))["Дані"]
    assert ws["A2"].value == 5 and ws["B2"].value == 0.25 and ws["B2"].number_format == "0%"
    assert ws["C2"].value == datetime(2026, 3, 10, 9, 30)  # local time, no tz in Excel
    assert ws["C2"].number_format == "DD.MM.YYYY HH:MM"
    assert ws["D2"].value.date() == date(2026, 3, 10)
    assert ws["E2"].value is None and ws["F2"].value == "n/a"
    assert ws["A3"].value == 0  # zero is a value, not an empty cell
    assert [ws.cell(row=3, column=c).value for c in range(2, 7)] == [None] * 5


def test_safe_url():
    assert safe_url("https://kava.ua/menu?x=1") == "https://kava.ua/menu?x=1"
    assert safe_url("http://kava.ua") == "http://kava.ua"
    for bad in ("javascript:alert(1)", "file:///C:/Windows", "ftp://x.ua", "https://",
                "https://kava.ua/a b", 'https://kava.ua/"x', "kava.ua", "", None,
                "https://" + "a" * 3000 + ".ua"):
        assert safe_url(bad) is None, bad


def test_http_url_becomes_link():
    book = Book()
    sheet = book.sheet("Дані", [Column("Сайт", kind="url")])
    sheet.append(["https://kava.ua"])
    ws = openpyxl.load_workbook(io.BytesIO(save(book)))["Дані"]
    assert ws["A2"].value == "https://kava.ua"
    assert ws["A2"].hyperlink.target == "https://kava.ua"


def test_fills_and_key_value_sheet():
    book = Book()
    sheet = book.sheet("Дані", [Column("Статус"), Column("Число", kind="int")])
    sheet.append(["Клієнт", 3], fills={0: "green", 1: "red"})
    summary = book.key_value("Підсумок")
    summary.title("Звіт")
    summary.section("Параметр", "Значення")
    summary.row("Лідів", 3, kinds=("text", "int"))
    summary.row("=підступ", "+1")
    wb = openpyxl.load_workbook(io.BytesIO(save(book)))
    assert wb["Дані"]["A2"].fill.fgColor.rgb.endswith("DCFCE7")
    assert wb["Дані"]["B2"].value == 3 and wb["Дані"]["B2"].fill.fgColor.rgb.endswith("FEE2E2")
    values = [row for row in wb["Підсумок"].iter_rows(values_only=True) if any(row)]
    assert ("Лідів", 3) in [tuple(row[:2]) for row in values]
    assert ("=підступ", "+1") in [tuple(row[:2]) for row in values]


def test_empty_book_is_a_valid_file():
    wb = openpyxl.load_workbook(io.BytesIO(save(Book())))
    assert len(wb.sheetnames) == 1


def test_formula_detection():
    assert all(is_formula_like(value) for value in DANGEROUS)
    assert not any(is_formula_like(value) for value in ("Кава", "067 123", "(050) 1", "1-2"))
