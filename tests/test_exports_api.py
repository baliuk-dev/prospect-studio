"""Excel export of leads (stage 8): POST /api/exports/leads. No network anywhere."""
import os
import time
from datetime import timedelta

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.database.session import dispose_engine, get_session_factory
from app.models import ActivityLog, Business, Contact, Interaction, Reminder
from app.models.mixins import utcnow
from app.services.exports import files
from tests.crm_data import add_reminder, create_lead, error_code, hours, set_status
from tests.helpers import make_alembic_config
from tests.report_data import (
    body_rows,
    column,
    export,
    insert_leads,
    key_values,
    rows,
    set_created,
    sheet_xml,
    update_business,
    workbook,
)
from tests.verification_jobs_data import add_business

# Stage 11.6 added «Демо-сайти» before «Підсумок».
SHEETS = ["Ліди", "Без сайту (вручну)", "Сайт не знайдено", "Потребують перевірки", "Телефони",
          "Контакти", "Взаємодії", "Нагадування", "Демо-сайти", "Підсумок"]


def exports_left() -> list[str]:
    directory = get_settings().exports_dir
    return sorted(p.name for p in directory.glob("*")) if directory.exists() else []


def test_export_all_has_every_sheet_and_real_data(client):
    category = client.post("/api/categories",
                           json={"name_uk": "Кав'ярні-тест", "slug": "kavyarni-test"})
    assert category.status_code == 201, category.text
    lead = create_lead(client, "Кав'ярня «Ранок»", category_id=category.json()["id"],
                       city_name="Львів", region_name="Львівська", address="вул. Ринок, 1",
                       phone="067 123 45 67", email="ranok@ukr.net", priority="HIGH",
                       note="Перший контакт — у понеділок")
    create_lead(client, "Порожній лід")  # only the name: empty cells, not "None"

    response = export(client)
    wb = workbook(response)
    assert wb.sheetnames == SHEETS
    assert response.headers["x-export-leads"] == "2"
    assert response.headers["cache-control"] == "no-store"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;") and "prospect-leads-all-" in disposition
    assert disposition.endswith('.xlsx"')

    leads = wb["Ліди"]
    header = rows(leads)[0]
    assert header[:5] == ("ID", "Назва бізнесу", "Категорія", "Місто", "Область")
    assert len(header) == 30  # 28 columns: coordinates and the score are two each
    by_id = {row[0]: dict(zip(header, row, strict=True)) for row in body_rows(leads)}
    ranok = by_id[lead["id"]]
    assert ranok["Назва бізнесу"] == "Кав'ярня «Ранок»"
    assert ranok["Категорія"] == "Кав'ярні-тест" and ranok["Місто"] == "Львів"
    assert ranok["Телефон"] == "+380671234567"  # text in E.164, not a number
    assert ranok["Email"] == "ranok@ukr.net"
    assert ranok["CRM-статус"] == "Новий" and ranok["Пріоритет"] == "Високий"
    assert ranok["Статус сайту"] == "Не перевірено"
    assert "Перший контакт" in ranok["Нотатки"]
    assert ranok["Джерела"] == "Вручну"
    empty = next(row for key, row in by_id.items() if key != lead["id"])
    assert empty["Телефон"] is None and empty["Категорія"] is None and empty["Email"] is None
    assert leads["I2"].data_type == "s" or leads["I3"].data_type == "s"

    phones = wb["Телефони"]
    assert column(phones, "Основний телефон") == ["+380671234567"]
    contacts = wb["Контакти"]
    assert sorted(column(contacts, "Тип контакту")) == ["Email", "Телефон"]
    summary = key_values(wb["Підсумок"])
    assert summary["Режим"] == "Усі ліди" and summary["Бізнесів"] == 2
    assert summary["Контактів"] == 2
    assert not exports_left()  # the temporary file is deleted after the response


def test_filtered_export_takes_every_matching_lead_not_one_page(client):
    insert_leads(130, city="Одеса", region="Одеська")
    insert_leads(7, prefix="Інше", city="Київ")

    response = export(client, {"mode": "filtered", "sheets": ["leads", "summary"]},
                      city="Одеса", sort="name", direction="desc")
    wb = workbook(response)
    assert wb.sheetnames == ["Ліди", "Підсумок"]
    names = column(wb["Ліди"], "Назва бізнесу")
    assert len(names) == 130 and len(set(names)) == 130
    assert names == sorted(names, reverse=True)  # the list's sort order is kept
    assert set(column(wb["Ліди"], "Місто")) == {"Одеса"}
    summary = key_values(wb["Підсумок"])
    assert summary["Режим"] == "Ліди за фільтрами"
    assert summary["Фільтр: Місто"] == "Одеса"
    assert response.headers["x-export-leads"] == "130"


def test_filtered_export_uses_lead_list_filters(client):
    hot = create_lead(client, "Гарячий", priority="URGENT", phone="0501112233")
    create_lead(client, "Холодний", priority="LOW")
    set_status(client, hot["id"], "INTERESTED")

    wb = workbook(export(client, {"mode": "filtered"}, crm_status="IN_WORK", contact="phone"))
    assert column(wb["Ліди"], "Назва бізнесу") == ["Гарячий"]
    summary = key_values(wb["Підсумок"])
    assert summary["Фільтр: CRM-статус"] == "У роботі"
    assert summary["Фільтр: Контакти"] == "Є телефон"
    assert export(client, {"mode": "filtered"}, crm_status="NOPE").status_code == 422


def test_selected_export_and_unknown_ids(client):
    first = create_lead(client, "Перший")
    create_lead(client, "Другий")
    third = create_lead(client, "Третій")
    response = export(client, {"mode": "selected", "business_ids": [third["id"], first["id"], 999]})
    wb = workbook(response)
    assert sorted(column(wb["Ліди"], "Назва бізнесу")) == ["Перший", "Третій"]
    summary = key_values(wb["Підсумок"])
    assert summary["Вибрано лідів"] == 3
    assert summary["Не знайдено або об'єднано з іншими"] == 1
    assert "prospect-leads-selected-" in response.headers["content-disposition"]


def test_columns_and_sheets_are_chosen(client):
    create_lead(client, "Лід", phone="0671234567", city_name="Київ")
    wb = workbook(export(client, {"mode": "all", "sheets": ["leads"],
                                  "columns": ["phone", "city", "phone"]}))
    assert wb.sheetnames == ["Ліди"]
    # id and name are always there; the registry order is kept, duplicates ignored
    assert rows(wb["Ліди"])[0] == ("ID", "Назва бізнесу", "Місто", "Телефон")


@pytest.mark.parametrize("body", [
    {"mode": "selected"},
    {"mode": "selected", "business_ids": []},
    {"mode": "selected", "business_ids": [0]},
    {"mode": "everything"},
    {"mode": "all", "sheets": []},
    {"mode": "all", "sheets": ["secret"]},
    {"mode": "all", "columns": []},
    {"mode": "all", "columns": ["password"]},
    {"mode": "selected", "business_ids": list(range(1, 5002))},
])
def test_export_request_validation(client, body):
    response = export(client, body)
    assert response.status_code == 422
    assert error_code(response) == "validation_error"


def test_formula_injection_is_neutralised(client):
    evil = create_lead(client, '=HYPERLINK("http://evil.example","Клік")', phone="0671234567",
                       note="+380 нотатка; =1+1", address="@SUM(A1)")
    client.post(f"/api/crm/leads/{evil['id']}/interactions",
                json={"kind": "NOTE", "text": "-2+3 формула"})
    response = export(client)
    for name, xml in sheet_xml(response).items():
        assert "<f>" not in xml and "<f " not in xml, name
    wb = workbook(response)
    cell = wb["Ліди"]["B2"]
    assert cell.value.startswith("=HYPERLINK") and cell.data_type == "s" and cell.quotePrefix
    assert column(wb["Ліди"], "Адреса") == ["@SUM(A1)"]
    # the note of a new lead is its first interaction (stage 7): both stay plain text
    assert sorted(column(wb["Взаємодії"], "Текст")) == ["+380 нотатка; =1+1", "-2+3 формула"]


def test_merged_and_deleted_businesses_are_not_exported_and_no_duplicates(client):
    with get_session_factory()() as db:
        keep = add_business(db, "Кава на розі")
        dup = add_business(db, "Кава на розі", phone="+380671234560")
        gone = add_business(db, "Закрита кав'ярня", phone=None)
    update_business(dup.id, is_deleted=True, merged_into_id=keep.id)
    update_business(gone.id, is_deleted=True)
    insert_leads(3)

    wb = workbook(export(client))
    ids = column(wb["Ліди"], "ID")
    assert len(ids) == len(set(ids)) == 4
    assert dup.id not in ids and gone.id not in ids
    assert dup.id not in column(wb["Контакти"], "ID бізнесу")
    dashboard = client.get("/api/dashboard").json()
    kpis = {kpi["key"]: kpi["value"] for kpi in dashboard["kpis"]}
    assert kpis["leads_total"] == len(ids)  # the same definition of a lead everywhere
    assert key_values(wb["Підсумок"])["Бізнесів"] == len(ids)


def test_deleted_contacts_are_not_exported(client):
    lead = create_lead(client, "Лід", phone="0671234567")
    extra = client.post(f"/api/crm/leads/{lead['id']}/contacts",
                        json={"type": "EMAIL", "value": "old@ukr.net"})
    assert extra.status_code == 201, extra.text
    assert client.delete(f"/api/crm/contacts/{extra.json()['id']}").status_code == 204
    wb = workbook(export(client))
    assert column(wb["Контакти"], "Значення") == ["0671234567"]
    assert column(wb["Ліди"], "Email") == [None]
    assert column(wb["Ліди"], "Додаткові контакти") == [None]


def test_website_status_sheets_keep_manual_decisions(client):
    manual = create_lead(client, "Без сайту вручну", phone="0671234567")
    found = create_lead(client, "Сайт є вручну")
    auto = create_lead(client, "Не знайдено авто")
    unsure = create_lead(client, "Невизначено")
    assert client.post(f"/api/verification/businesses/{manual['id']}/manual",
                       json={"decision": "NO_WEBSITE"}).status_code == 200
    assert client.post(f"/api/verification/businesses/{found['id']}/manual",
                       json={"decision": "HAS_WEBSITE", "url": "https://kava.com.ua"}
                       ).status_code == 200
    update_business(auto["id"], website_status="WEBSITE_NOT_FOUND")
    update_business(unsure["id"], website_status="UNCERTAIN")

    wb = workbook(export(client))
    assert column(wb["Без сайту (вручну)"], "Назва бізнесу") == ["Без сайту вручну"]
    assert column(wb["Без сайту (вручну)"], "Статус сайту") == ["Без сайту (вручну)"]
    assert column(wb["Сайт не знайдено"], "Назва бізнесу") == ["Не знайдено авто"]
    assert column(wb["Потребують перевірки"], "Назва бізнесу") == ["Невизначено"]
    leads = {row[1]: row for row in body_rows(wb["Ліди"])}
    header = rows(wb["Ліди"])[0]
    site = leads["Сайт є вручну"][header.index("Вебсайт")]
    assert site == "https://kava.com.ua"
    link = next(c for c in wb["Ліди"]["N"] if c.value == site)
    assert link.hyperlink.target == site
    summary = key_values(wb["Підсумок"])
    assert summary["Без сайту (вручну)"] == 1 and summary["Не перевірено"] == 0


def test_phones_sheet_is_a_call_list_without_do_not_contact(client):
    ok = create_lead(client, "Дзвонити", phone="0671234567")
    blocked = create_lead(client, "Не дзвонити", phone="0671234568")
    create_lead(client, "Без телефону", email="a@ukr.net")
    set_status(client, blocked["id"], "DO_NOT_CONTACT")
    client.post(f"/api/crm/leads/{ok['id']}/contacts",
                json={"type": "PHONE", "value": "0441234567"})
    wb = workbook(export(client))
    phones = wb["Телефони"]
    assert column(phones, "Назва бізнесу") == ["Дзвонити"]
    assert column(phones, "Основний телефон") == ["+380671234567"]
    assert column(phones, "Інші телефони") == ["+380441234567"]
    assert key_values(wb["Підсумок"])["Лідів у списку «Телефони»"] == 1


def test_interactions_and_reminders_sheets(client):
    lead = create_lead(client, "Лід")
    client.post(f"/api/crm/leads/{lead['id']}/interactions",
                json={"kind": "CALL", "text": "Домовились про зустріч"})
    reminder = add_reminder(client, lead["id"], utcnow() + hours(30), text="Надіслати демо")
    done = add_reminder(client, lead["id"], utcnow() + hours(2), text="Передзвонити")
    client.patch(f"/api/crm/reminders/{done['id']}", json={"is_done": True})

    wb = workbook(export(client, tz_offset=-120))
    interactions = wb["Взаємодії"]
    assert column(interactions, "Тип взаємодії") == ["Телефонна розмова"]
    assert column(interactions, "Текст") == ["Домовились про зустріч"]
    reminders = {row[2]: row for row in body_rows(wb["Нагадування"])}
    assert set(reminders) == {"Надіслати демо", "Передзвонити"}
    assert reminders["Передзвонити"][5] is not None  # done at
    assert reminders["Надіслати демо"][5] is None
    lead_row = dict(zip(rows(wb["Ліди"])[0], body_rows(wb["Ліди"])[0], strict=True))
    assert lead_row["Наступна дія"] == "Надіслати демо"
    # dates are local (UTC+2 here): the due time is shifted by two hours
    due = lead_row["Дата наступної дії"]
    expected = (utcnow() + hours(30) + timedelta(hours=2)).replace(tzinfo=None)
    assert abs((due - expected).total_seconds()) < 120
    assert reminder["id"] != done["id"]
    summary = key_values(wb["Підсумок"])
    assert summary["Взаємодій"] == 1 and summary["Нагадувань"] == 2
    assert summary["Часовий пояс"] == "UTC+02:00"


def test_large_export_is_chunked_and_complete(client):
    ids = insert_leads(1205, prefix="Масовий")
    response = export(client, {"mode": "all", "sheets": ["leads", "phones", "summary"]})
    wb = workbook(response)
    exported = column(wb["Ліди"], "ID")
    assert len(exported) == 1205 and sorted(exported) == sorted(ids)
    phones = column(wb["Телефони"], "Основний телефон")
    assert len(phones) == 1205 and all(isinstance(p, str) and p.startswith("+380")
                                       for p in phones)
    assert key_values(wb["Підсумок"])["Бізнесів"] == 1205


def test_export_does_not_change_the_database(client):
    lead = create_lead(client, "Лід", phone="0671234567")
    add_reminder(client, lead["id"], utcnow() - hours(3))

    def snapshot():
        with get_session_factory()() as db:
            return (
                [tuple(row) for row in db.execute(select(Business.id, Business.updated_at,
                                                         Business.crm_status))],
                db.scalar(select(func.count(ActivityLog.id))),
                db.scalar(select(func.count(Contact.id))),
                db.scalar(select(func.count(Interaction.id))),
                [tuple(row) for row in db.execute(select(Reminder.id, Reminder.is_done))],
            )

    before = snapshot()
    workbook(export(client))
    workbook(export(client, {"mode": "filtered"}, q="Лід"))
    assert snapshot() == before


def test_period_from_the_reports_page_limits_filtered_export(client):
    fresh = create_lead(client, "Свіжий")
    old = create_lead(client, "Старий")
    set_created(old["id"], utcnow() - timedelta(days=45))

    wb = workbook(export(client, {"mode": "filtered"}, period="30d", tz_offset=0))
    assert column(wb["Ліди"], "Назва бізнесу") == ["Свіжий"]
    assert key_values(wb["Підсумок"])["Фільтр: Додано в базу"].startswith("Останні 30 днів")
    # mode "all" ignores filters and the period
    assert len(column(workbook(export(client, {"mode": "all"}, period="30d"))["Ліди"],
                      "ID")) == 2
    assert fresh["id"] != old["id"]
    bad = export(client, {"mode": "filtered"}, period="custom", date_from="2026-02-01",
                 date_to="2026-01-01")
    assert bad.status_code == 422


def test_too_large_export_is_refused(client, monkeypatch):
    insert_leads(101)
    monkeypatch.setenv("EXPORT_MAX_LEADS", "100")
    get_settings.cache_clear()
    response = export(client)
    assert response.status_code == 422
    assert error_code(response) == "export_too_large"
    assert "EXPORT_MAX_LEADS" in response.json()["error"]["message"]
    assert client.get("/api/exports/leads/options").json()["max_leads"] == 100
    assert workbook(export(client, {"mode": "selected", "business_ids": [1, 2]}))
    assert not exports_left()


def test_parallel_exports_are_limited(client):
    for _ in range(files.MAX_PARALLEL):
        assert files._slots.acquire(blocking=False)
    try:
        response = export(client)
        assert response.status_code == 429
        assert error_code(response) == "export_busy"
        assert client.get("/api/reports/export").status_code == 429
    finally:
        for _ in range(files.MAX_PARALLEL):
            files._slots.release()
    assert export(client).status_code == 200


def test_failed_export_leaves_no_file_and_hides_details(client, monkeypatch):
    create_lead(client, "Лід")

    def broken(*args, **kwargs):
        raise RuntimeError("disk is on fire at C:\\secret")

    monkeypatch.setattr("app.api.routes.exports.fill_workbook", broken)
    response = export(client)
    assert response.status_code == 500
    assert error_code(response) == "export_failed"
    assert "secret" not in response.text
    assert not exports_left()


def test_stale_temporary_files_are_cleaned(client):
    directory = get_settings().exports_dir
    directory.mkdir(parents=True, exist_ok=True)
    stale = directory / f"{files.PREFIX}old.xlsx"
    stale.write_bytes(b"x")
    old = time.time() - files.STALE_SECONDS - 60
    os.utime(stale, (old, old))
    fresh = directory / f"{files.PREFIX}fresh.xlsx"
    fresh.write_bytes(b"x")
    foreign = directory / "keep-me.txt"
    foreign.write_bytes(b"x")
    workbook(export(client))
    assert not stale.exists()
    assert fresh.exists() and foreign.exists()  # recent or not ours: left alone


def test_export_options(client):
    options = client.get("/api/exports/leads/options").json()
    assert [s["key"] for s in options["sheets"]][:2] == ["leads", "no_website"]
    columns = {c["key"]: c for c in options["columns"]}
    assert columns["id"]["required"] and columns["name"]["required"]
    assert len(columns) == 28
    assert options["max_selected"] == 5000
    assert options["max_leads"] == get_settings().export_max_leads


def test_export_on_outdated_schema(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0004")
    dispose_engine()
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        response = export(test_client)
        assert response.status_code == 503
        assert error_code(response) == "schema_outdated"
        assert "alembic upgrade head" in response.json()["error"]["message"]
        assert test_client.get("/api/reports").status_code == 503
        assert test_client.get("/api/reports/export").status_code == 503


def test_leads_page_has_export_controls(client):
    text = client.get("/leads").text
    for marker in ('id="ld-export-open"', 'id="ld-bulk-export"', "/static/js/export-dialog.js",
                   "/static/css/export.css"):
        assert marker in text, marker
    assert client.get("/static/js/export-dialog.js").status_code == 200
