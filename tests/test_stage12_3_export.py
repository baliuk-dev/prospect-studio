"""Stage 12.3: faster Excel export - presets, the fast row writer (same XML as openpyxl),
stored scores reused, only the data the chosen sheets need, background jobs with real
progress, cancel, errors, memory. No network anywhere."""
import io
import threading
import time
import tracemalloc
import zipfile
from datetime import date, datetime

import openpyxl
import pytest
from lxml import etree
from sqlalchemy import event

from app.core.config import get_settings
from app.database.session import get_engine
from app.services.exports import jobs
from app.services.exports import leads as export_leads
from app.services.exports.xlsx import FAST_WRITER, Book, Column
from tests.crm_data import add_reminder, create_lead, hours, set_status
from tests.report_data import (
    body_rows,
    export,
    insert_leads,
    key_values,
    rows,
    update_business,
    workbook,
)

LEADS_PRESET = {"mode": "all", "sheets": ["leads", "summary"],
                "columns": list(export_leads.LEADS_PRESET_COLUMNS)}
DANGEROUS = ["=1+1", '=HYPERLINK("http://evil","x")', "+380671234567", "-5+3", "@SUM(A1)",
             "\t=1", " =1+1", "＝1+1"]


def exports_left() -> list[str]:
    directory = get_settings().exports_dir
    return sorted(p.name for p in directory.glob("*")) if directory.exists() else []


def by_header(sheet) -> list[dict]:
    table = rows(sheet)
    return [dict(zip(table[0], row, strict=True)) for row in table[1:]]


def wait_job(client, job_id: str, timeout: float = 30) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = client.get(f"/api/exports/jobs/{job_id}").json()
        if state["state"] != "running":
            return state
        time.sleep(0.05)
    raise AssertionError("the export job did not finish")


def seed(client) -> list[dict]:
    category = client.post("/api/categories",
                           json={"name_uk": "Кав'ярні-12-3", "slug": "kavyarni-12-3-test"})
    assert category.status_code == 201, category.text
    made = [
        create_lead(client, "Кав'ярня «Ранок»", category_id=category.json()["id"],
                    city_name="Львів", region_name="Львівська", address="вул. Ринок, 1",
                    phone="067 123 45 67", email="ranok@ukr.net", priority="HIGH",
                    note="Перший контакт"),
        create_lead(client, "=1+1 підступна назва", city_name="@SUM(A1)", phone="0501112233"),
        create_lead(client, "Порожній лід"),
    ]
    set_status(client, made[0]["id"], "TO_CONTACT")
    add_reminder(client, made[0]["id"], datetime.now() + hours(5), "Передзвонити")
    return made


# ---------- options & presets ----------

def test_options_have_presets_and_big_export_default(client):
    options = client.get("/api/exports/leads/options").json()
    presets = {p["key"]: p for p in options["presets"]}
    assert list(presets) == ["leads", "full"]
    assert presets["leads"]["label"] == "Лише ліди"
    assert presets["leads"]["sheets"] == ["leads", "summary"]
    assert {"phone", "email", "crm_status", "priority", "score", "website_status"} <= set(
        presets["leads"]["columns"])
    assert presets["full"]["label"] == "Повний звіт"
    assert presets["full"]["sheets"] == [s["key"] for s in options["sheets"]]
    assert presets["full"]["columns"] == [c["key"] for c in options["columns"]]
    assert options["big_export"] == 20000 and options["big_preset"] == "leads"
    known = {c["key"] for c in options["columns"]}
    assert set(presets["leads"]["columns"]) <= known


def test_leads_preset_has_the_same_values_and_counters_as_the_full_report(client):
    made = seed(client)
    full = workbook(export(client))
    preset = workbook(export(client, LEADS_PRESET))
    assert preset.sheetnames == ["Ліди", "Підсумок"]
    full_rows = {row["ID"]: row for row in by_header(full["Ліди"])}
    preset_rows = by_header(preset["Ліди"])
    assert [row["ID"] for row in preset_rows] == [row["ID"] for row in by_header(full["Ліди"])]
    for row in preset_rows:  # every preset column has exactly the full report's value
        assert row == {key: full_rows[row["ID"]][key] for key in row}
    first = next(row for row in preset_rows if row["ID"] == made[0]["id"])
    assert first["Телефон"] == "+380671234567" and first["CRM-статус"] == "До контакту"
    assert first["Бал"] is not None and first["Група оцінки"]
    full_summary, preset_summary = key_values(full["Підсумок"]), key_values(preset["Підсумок"])
    for label in ("Бізнесів", "Контактів", "Взаємодій", "Нагадувань", "  з них активних",
                  "  з них закритих"):
        assert preset_summary[label] == full_summary[label], label
    assert preset_summary["Нагадувань"] >= 1 and preset_summary["Взаємодій"] >= 1


def test_formula_injection_stays_text_in_the_fast_export(client):
    for business_id, value in zip(insert_leads(len(DANGEROUS)), DANGEROUS, strict=True):
        update_business(business_id, address=value)
    response = export(client, LEADS_PRESET)
    wb = workbook(response)
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        xml = "".join(archive.read(n).decode() for n in archive.namelist()
                      if n.startswith("xl/worksheets/sheet"))
    assert "<f>" not in xml and "<f " not in xml
    sheet = wb["Ліди"]
    header = rows(sheet)[0]
    address = header.index("Адреса") + 1
    seen = set()
    for row in range(2, sheet.max_row + 1):
        cell = sheet.cell(row=row, column=address)
        seen.add(cell.value)
        assert cell.data_type == "s" and cell.quotePrefix is True
    assert seen == set(DANGEROUS)


# ---------- the fast writer ----------

def _book(fast: bool) -> bytes:
    book = Book(fast=fast)
    sheet = book.sheet("Дані", [Column("Текст"), Column("Ціле", kind="int"),
                                Column("Частка", kind="percent"), Column("Коли", kind="datetime"),
                                Column("День", kind="date"), Column("Сайт", kind="url"),
                                Column("Координата", kind="coord"), Column("Дріб", kind="float")])
    texts = [" пробіли ", "a&b<c>\"d'", "\r=1", "#N/A", "Текст", "=1+1", "ok\x0bok", "x\uffffy"]
    for index in range(40):
        sheet.append([texts[index % len(texts)], index, index / 40,
                      datetime(2026, 1, 1, 10, index % 60), date(2026, 2, 1),
                      ["https://kava.ua/?a=1&b=2", "javascript:alert(1)", None][index % 3],
                      50.123456 + index, float("inf") if index == 5 else 1.5],
                     fills={0: "green", 1: "red", 5: "blue"} if index % 4 == 0 else None)
    summary = book.key_value("Підсумок")
    summary.title("Звіт")
    summary.section("Параметр", "Значення")
    summary.row("Лідів", 3, kinds=("text", "int"))
    summary.row("Так/ні", True, 1.5, datetime(2026, 1, 1, 9, 0))
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.skipif(not FAST_WRITER, reason="the fast writer needs openpyxl 3.1")
def test_fast_writer_writes_the_same_xml_as_openpyxl():
    fast = zipfile.ZipFile(io.BytesIO(_book(True)))
    reference = zipfile.ZipFile(io.BytesIO(_book(False)))
    assert sorted(fast.namelist()) == sorted(reference.namelist())
    for name in fast.namelist():
        if name == "docProps/core.xml":  # the creation time
            continue
        a = etree.tostring(etree.fromstring(fast.read(name)), method="c14n")
        b = etree.tostring(etree.fromstring(reference.read(name)), method="c14n")
        assert a == b, name


def test_fast_file_opens_with_values_styles_and_links():
    wb = openpyxl.load_workbook(io.BytesIO(_book(True)))
    ws = wb["Дані"]
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref == "A1:H41"
    assert ws["A1"].font.bold is True
    assert ws["A2"].value == " пробіли " and ws["A2"].fill.fgColor.rgb.endswith("DCFCE7")
    assert ws["A3"].value == "a&b<c>\"d'"
    assert ws["A4"].value in ("\r=1", "\n=1") and ws["A4"].quotePrefix is True
    assert ws["A5"].value == "#N/A" and ws["A5"].data_type == "s"  # text, not an error
    assert ws["A8"].value == "okok" and ws["A9"].value == "xy"
    assert ws["B3"].value == 1 and ws["C3"].number_format == "0%"
    assert ws["D3"].value == datetime(2026, 1, 1, 10, 1)
    assert ws["D3"].number_format == "DD.MM.YYYY HH:MM"
    assert ws["F2"].hyperlink.target == "https://kava.ua/?a=1&b=2"
    assert ws["F3"].hyperlink is None and ws["F4"].value is None
    assert ws["G2"].number_format == "0.000000" and ws["H7"].value is None  # inf: empty
    values = [row for row in wb["Підсумок"].iter_rows(values_only=True) if any(row)]
    assert ("Так/ні", "Так", 1.5, datetime(2026, 1, 1, 9, 0)) in values


def test_failed_book_leaves_no_temporary_files(tmp_path):
    book = Book()
    sheet = book.sheet("Дані", [Column("Текст")])
    sheet.append(["a"])
    writer = book.wb.worksheets[0]._writer
    assert writer is not None
    book.discard()
    import os
    assert not os.path.exists(writer.out)


# ---------- what is loaded ----------

def test_stored_scores_are_reused_and_only_stale_ones_calculated(client, monkeypatch):
    made = seed(client)
    from app.services.scoring import service as scoring

    calls: list[list[int]] = []
    original = scoring.calculate

    def counting(db, ids, rules=None):
        ids = list(ids)
        calls.append(ids)
        return original(db, ids, rules)

    monkeypatch.setattr(scoring, "calculate", counting)
    wb = workbook(export(client, LEADS_PRESET))
    assert calls == []  # every stored score is fresh: nothing recalculated
    scores = {row["ID"]: row["Бал"] for row in by_header(wb["Ліди"])}
    for lead in made:
        detail = client.get(f"/api/crm/leads/{lead['id']}/score")
        if detail.status_code == 200 and detail.json().get("tier") != "EXCLUDED":
            assert scores[lead["id"]] == detail.json()["score"]

    # a stale row (made with other rules) is calculated, the fresh ones are not
    from sqlalchemy import text

    from app.database.session import get_session_factory

    with get_session_factory()() as db:
        db.execute(text("UPDATE lead_scores SET rules_version = 'old' WHERE business_id = :id"),
                   {"id": made[1]["id"]})
        db.commit()
    workbook(export(client, LEADS_PRESET))
    assert calls and all(set(ids) <= {made[1]["id"]} for ids in calls)


def test_leads_preset_does_not_read_interactions_rows(client):
    seed(client)
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", record)
    try:
        workbook(export(client, LEADS_PRESET))
    finally:
        event.remove(engine, "before_cursor_execute", record)
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert not any("interactions.text" in s for s in selects)  # only counts, not notes
    assert not any("business_sources.raw" in s for s in selects)  # no recalculation
    assert len(selects) < 40


# ---------- background jobs ----------

def test_job_reports_progress_and_gives_the_file_once(client):
    insert_leads(1200, city="Одеса", region="Одеська")
    response = client.post("/api/exports/leads/jobs", json=LEADS_PRESET)
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["state"] == "running" and job["total"] == 1200
    final = wait_job(client, job["id"])
    assert final["state"] == "done", final
    assert final["leads"] == 1200 and final["phase"] == "done" and final["size"] > 0
    assert final["filename"].startswith("prospect-leads-all-") and final["elapsed"] >= 0
    file = client.get(f"/api/exports/jobs/{job['id']}/file")
    wb = workbook(file)
    assert file.headers["x-export-leads"] == "1200"
    assert len(body_rows(wb["Ліди"])) == 1200
    assert not exports_left()  # deleted after the download
    assert client.get(f"/api/exports/jobs/{job['id']}/file").status_code == 404
    assert client.get(f"/api/exports/jobs/{job['id']}").status_code == 404


def test_job_progress_is_real(client, monkeypatch):
    insert_leads(1100)
    seen: list[tuple] = []
    original = jobs.ExportJob.progress

    def spy(self, phase, done, total):
        seen.append((phase, done, total))
        original(self, phase, done, total)

    monkeypatch.setattr(jobs.ExportJob, "progress", spy)
    job = client.post("/api/exports/leads/jobs", json={"mode": "all"}).json()
    assert wait_job(client, job["id"])["state"] == "done"
    rows_seen = [(done, total) for phase, done, total in seen if phase == "rows"]
    assert rows_seen == [(0, 1100), (500, 1100), (1000, 1100)]  # chunk by chunk
    saves = [(done, total) for phase, done, total in seen if phase == "save"]
    assert saves[0] == (0, 10) and saves[-1] == (1, 1)
    phases = [phase for phase, _, _ in seen]
    assert phases.index("ids") < phases.index("rows") < phases.index("summary") \
        < phases.index("save")
    client.get(f"/api/exports/jobs/{job['id']}/file")


def test_job_can_be_cancelled_and_frees_the_slot(client, monkeypatch):
    insert_leads(20)
    started = threading.Event()

    def slow_fill(db, book, request, filters, ids, *, progress=None, **kwargs):
        started.set()
        for step in range(400):
            progress("rows", step, 400)
            time.sleep(0.01)
        raise AssertionError("not cancelled")

    monkeypatch.setattr("app.api.routes.exports.fill_workbook", slow_fill)
    job = client.post("/api/exports/leads/jobs", json={"mode": "all"}).json()
    assert started.wait(10)
    state = client.get(f"/api/exports/jobs/{job['id']}").json()
    assert state["phase"] == "rows" and state["percent"] is not None
    assert client.delete(f"/api/exports/jobs/{job['id']}").status_code == 200
    jobs.wait(job["id"])
    assert client.get(f"/api/exports/jobs/{job['id']}").json()["state"] == "cancelled"
    assert not exports_left()
    monkeypatch.undo()
    for _ in range(3):  # both export slots are free again
        again = client.post("/api/exports/leads/jobs", json=LEADS_PRESET).json()
        assert wait_job(client, again["id"])["state"] == "done"
        client.get(f"/api/exports/jobs/{again['id']}/file")


def test_job_failure_is_reported_clearly(client, monkeypatch):
    insert_leads(5)

    def broken(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr("app.api.routes.exports.fill_workbook", broken)
    job = client.post("/api/exports/leads/jobs", json={"mode": "all"}).json()
    final = wait_job(client, job["id"])
    assert final["state"] == "failed" and final["code"] == "export_failed"
    assert "журналі" in final["error"] and "disk on fire" not in final["error"]
    assert not exports_left()
    assert client.get(f"/api/exports/jobs/{job['id']}/file").status_code == 409


def test_job_checks_the_limit_at_once(client, monkeypatch):
    insert_leads(101, phone=False)
    monkeypatch.setenv("EXPORT_MAX_LEADS", "100")
    get_settings.cache_clear()
    response = client.post("/api/exports/leads/jobs", json={"mode": "all"})
    assert response.status_code in (400, 422) and "export_too_large" in response.text
    monkeypatch.setenv("EXPORT_MAX_LEADS", "1000")
    get_settings.cache_clear()
    for _ in range(3):  # the refused request did not keep a slot
        job = client.post("/api/exports/leads/jobs", json=LEADS_PRESET).json()
        assert wait_job(client, job["id"])["state"] == "done"
        client.get(f"/api/exports/jobs/{job['id']}/file")


def test_unknown_job(client):
    assert client.get("/api/exports/jobs/nope").status_code == 404
    assert client.delete("/api/exports/jobs/nope").status_code == 404


# ---------- memory ----------

def _peak(db, count_ids: list[int]) -> int:
    from app.models.mixins import utcnow
    from app.schemas.exports import LeadExportRequest
    from app.services.crm.leads import LeadFilters

    request = LeadExportRequest(mode="all")
    tracemalloc.start()
    try:
        book = Book()
        export_leads.fill_workbook(db, book, request, LeadFilters(), count_ids, tz_offset=0,
                                   generated=utcnow())
        book.save(io.BytesIO())
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_big_export_memory_does_not_grow_with_the_base(client):
    ids = insert_leads(3000, website_url="https://kava.ua")
    from app.database.session import get_session_factory

    with get_session_factory()() as db:
        small = _peak(db, ids[:600])
        big = _peak(db, ids)
    # 5x the leads: the peak grows far less than 5x (rows are streamed to disk; only
    # small per-link tuples and the id list grow with the export)
    assert big < small * 2.5, (small, big)
