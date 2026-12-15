"""Stage 11.2: lead import from CSV / Excel (parse, mapping, preview, apply, report)."""
import io

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import ValidationAppError
from app.models import ActivityLog, Business, BusinessSource, Contact
from app.services.crm.activity import describe
from app.services.imports import parse
from tests.crm_data import create_lead, error_code

HEADER = "Назва;Телефон;Місто;Email;Сайт;Нотатка\n"


def upload(client, content: bytes, name="leads.csv"):
    return client.post("/api/imports", files={"file": (name, content, "text/csv")})


def csv_bytes(rows: list[str], header=HEADER, encoding="utf-8") -> bytes:
    return (header + "\n".join(rows) + "\n").encode(encoding)


def uploaded(client, rows, **kwargs) -> dict:
    response = upload(client, csv_bytes(rows, **kwargs))
    assert response.status_code == 201, response.text
    return response.json()


def body(batch, **options):
    return {"mapping": batch["mapping"], "options": options}


def count(db_session_factory, model):
    with db_session_factory() as db:
        return db.scalar(select(func.count()).select_from(model))


def factory():
    from app.database.session import get_session_factory

    return get_session_factory()


# ---------- parsing ----------

def test_header_synonyms():
    assert parse.suggest("Телефон 1") == "phone"
    assert parse.suggest("E-mail") == "email"
    assert parse.suggest("Назва компанії") == "name"
    assert parse.suggest("Instagram") == "instagram"
    assert parse.suggest("Щось інше") is None
    mapping = parse.suggest_mapping(["Назва", "Телефон", "Телефон 2", "Місто"])
    assert mapping == {"0": "name", "1": "phone", "2": None, "3": "city"}


def test_csv_cp1251_and_comma_delimiter(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes("Назва,Місто\r\nКава,Львів\r\n,\r\nЧай,Київ\r\n".encode("cp1251"))
    headers, rows = parse.read_file(path, "csv", 100)
    assert headers == ["Назва", "Місто"] and rows == [["Кава", "Львів"], ["Чай", "Київ"]]


def test_xlsx_values_are_text_and_formulas_are_not_evaluated(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Назва", "Телефон", "Сума"])
    sheet.append(["Кава", 380671234567, "=1+1"])
    path = tmp_path / "a.xlsx"
    workbook.save(path)
    headers, rows = parse.read_file(path, "xlsx", 100)
    assert headers == ["Назва", "Телефон", "Сума"]
    assert rows[0][:2] == ["Кава", "380671234567"]
    assert rows[0][2] in ("", "=1+1")  # no cached value: nothing is computed


def test_limits_and_bad_files(tmp_path):
    path = tmp_path / "a.csv"
    path.write_text("Назва\n" + "\n".join(f"Бізнес {i}" for i in range(20)), encoding="utf-8")
    with pytest.raises(ValidationAppError) as error:
        parse.read_file(path, "csv", 10)
    assert error.value.code == "too_many_rows"
    path.write_text("Назва\n", encoding="utf-8")
    with pytest.raises(ValidationAppError):
        parse.read_file(path, "csv", 10)
    with pytest.raises(ValidationAppError):
        parse.file_kind("leads.xls")
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ValidationAppError):
        parse.read_file(bad, "xlsx", 10)


# ---------- API ----------

def test_upload_stores_a_random_name_and_suggests_mapping(client):
    response = upload(client, csv_bytes(["Кава;067 123 45 67;Львів;;;"]), name="../../evil.csv")
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch["filename"] == "evil.csv" and batch["total_rows"] == 1
    assert batch["mapping"]["0"] == "name" and batch["mapping"]["1"] == "phone"
    files = list(get_settings().imports_dir.iterdir())
    assert len(files) == 1 and files[0].name != "evil.csv" and len(files[0].stem) == 32
    assert upload(client, b"", name="a.csv").status_code == 422
    assert upload(client, b"x", name="a.txt").status_code == 422


def test_upload_size_limit(client, monkeypatch):
    monkeypatch.setenv("IMPORT_MAX_MB", "1")
    get_settings.cache_clear()
    big = csv_bytes(["Кава;;;;;" + "x" * 100] * 12000)
    response = upload(client, big)
    assert response.status_code == 413 and error_code(response) == "file_too_large"
    assert list(get_settings().imports_dir.glob("*")) == []


def test_preview_changes_nothing_and_finds_duplicates(client):
    existing = create_lead(client, "Кава", city_name="Львів", phone="067 123 45 67")
    other = create_lead(client, "Інша назва", phone="050 111 22 33")
    batch = uploaded(client, [
        "Кава;;Львів;;;",                    # same name + city
        "Квіти;050 111 22 33;Київ;;;",       # same phone as another lead
        "Нова;063 000 00 01;Київ;;;",        # new
        "Нова;;Київ;;;",                     # repeat of the previous row
        ";067;;;;",                          # no name
    ])
    before = count(factory(), Business)
    response = client.post(f"/api/imports/{batch['id']}/preview", json=body(batch))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["summary"] == {**data["summary"], "total": 5, "new": 1, "duplicates": 2,
                               "file_duplicates": 1, "errors": 1}
    by_row = {row["row"]: row for row in data["rows"]}
    assert by_row[1]["action"] == "skip" and by_row[1]["duplicate_of"] == existing["id"]
    assert by_row[2]["duplicate_of"] == other["id"]
    assert by_row[4]["action"] == "file_duplicate"
    assert by_row[5]["action"] == "error"
    assert count(factory(), Business) == before


def test_mapping_is_validated(client):
    batch = uploaded(client, ["Кава;;Львів;;;"])
    no_name = {"mapping": {"0": None, "1": "phone"}, "options": {}}
    response = client.post(f"/api/imports/{batch['id']}/preview", json=no_name)
    assert response.status_code == 422 and error_code(response) == "invalid_mapping"
    twice = {"mapping": {"0": "name", "1": "phone", "2": "phone"}, "options": {}}
    assert client.post(f"/api/imports/{batch['id']}/preview", json=twice).status_code == 422
    unknown = {"mapping": {"0": "name", "9": "phone"}, "options": {}}
    assert client.post(f"/api/imports/{batch['id']}/preview", json=unknown).status_code == 422
    bad_field = {"mapping": {"0": "password"}, "options": {}}
    assert client.post(f"/api/imports/{batch['id']}/preview", json=bad_field).status_code == 422


def test_apply_skip_never_touches_existing_leads(client):
    existing = create_lead(client, "Кава", city_name="Львів", phone="067 123 45 67",
                           address="вул. Стара, 1")
    batch = uploaded(client, [
        "Кава;050 321 54 76;Львів;new@kava.ua;https://kava.ua;нова нотатка",
        "Пекарня;0501112233, 0672223344;Київ;bad-email;not a site;Перший дзвінок",
        "=HYPERLINK(\"x\");;;;;",
    ])
    response = client.post(f"/api/imports/{batch['id']}/apply", json=body(batch))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["summary"]["created"] == 2 and data["summary"]["skipped"] == 1
    assert data["batch"]["status"] == "APPLIED"
    card = client.get(f"/api/crm/leads/{existing['id']}").json()
    assert card["address"] == "вул. Стара, 1" and card["website_url"] is None
    assert [c["value"] for c in card["contacts"]] == ["+380671234567"]
    rows = {row["row"]: row for row in data["rows"]}
    bakery = client.get(f"/api/crm/leads/{rows[2]['business_id']}").json()
    phones = sorted(c["value"] for c in bakery["contacts"] if c["type"] == "PHONE")
    assert phones == ["+380501112233", "+380672223344"]
    assert not [c for c in bakery["contacts"] if c["type"] == "EMAIL"]
    assert bakery["website_url"] is None
    assert len(rows[2]["warnings"]) == 2
    with factory()() as db:
        source = db.scalar(select(BusinessSource).where(
            BusinessSource.business_id == rows[2]["business_id"]))
        assert source.source == "import" and source.source_id == f"import-{batch['id']}-2"
        entry = db.scalar(select(ActivityLog).where(
            ActivityLog.business_id == rows[2]["business_id"], ActivityLog.action == "created"))
        assert entry.actor == "import" and describe(entry).startswith("Бізнес імпортовано")
    # applied once only; the file is gone; the report is kept
    again = client.post(f"/api/imports/{batch['id']}/apply", json=body(batch))
    assert again.status_code == 409 and error_code(again) == "import_applied"
    assert list(get_settings().imports_dir.glob("*")) == []
    report = client.get(f"/api/imports/{batch['id']}")
    assert report.status_code == 200 and len(report.json()["rows"]) == 3
    csv_report = client.get(f"/api/imports/{batch['id']}/report.csv")
    assert csv_report.status_code == 200
    text = csv_report.content.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "\n3;=HYPERLINK" not in text
    assert client.delete(f"/api/imports/{batch['id']}").status_code == 409


def test_apply_add_contacts_adds_only_new_values(client):
    existing = create_lead(client, "Кава", city_name="Львів", phone="067 123 45 67")
    batch = uploaded(client, ["Кава;067 123 45 67, 050 321 54 76;Львів;hi@kava.ua;kava.ua;"])
    response = client.post(f"/api/imports/{batch['id']}/apply",
                           json=body(batch, duplicates="add_contacts"))
    assert response.status_code == 200, response.text
    row = response.json()["rows"][0]
    assert row["action"] == "contacts_added" and row["business_id"] == existing["id"]
    card = client.get(f"/api/crm/leads/{existing['id']}").json()
    values = sorted(c["value"] for c in card["contacts"])
    assert values == sorted(["+380671234567", "+380503215476", "hi@kava.ua"])
    assert card["website_url"] is None  # fill_empty is off
    assert response.json()["summary"]["contacts_added"] == 2
    assert count(factory(), Business) == 1


def test_fill_empty_fills_only_empty_fields(client):
    existing = create_lead(client, "Кава", city_name="Львів", address="вул. Стара, 1")
    batch = uploaded(client, ["Кава;;Львів;;kava.ua;"],
                     header="Назва;Телефон;Місто;Email;Сайт;Адреса\n")
    batch["mapping"]["5"] = "address"
    response = client.post(f"/api/imports/{batch['id']}/apply",
                           json=body(batch, duplicates="add_contacts", fill_empty=True))
    assert response.status_code == 200, response.text
    card = client.get(f"/api/crm/leads/{existing['id']}").json()
    assert card["website_url"] == "https://kava.ua"
    assert card["address"] == "вул. Стара, 1"


def test_apply_create_policy_and_tag(client):
    create_lead(client, "Кава", city_name="Львів")
    tag = client.post("/api/crm/tags", json={"name": "Імпорт"}).json()
    batch = uploaded(client, ["Кава;;Львів;;;", "Чай;;;;;"])
    response = client.post(f"/api/imports/{batch['id']}/apply",
                           json=body(batch, duplicates="create", tag_id=tag["id"],
                                     default_city="Одеса", crm_status="TO_CONTACT"))
    assert response.status_code == 200, response.text
    assert response.json()["summary"]["created"] == 2
    rows = response.json()["rows"]
    tea = client.get(f"/api/crm/leads/{rows[1]['business_id']}").json()
    assert tea["city_name"] == "Одеса" and tea["crm_status"] == "TO_CONTACT"
    assert [t["name"] for t in tea["tags"]] == ["Імпорт"]
    assert count(factory(), Business) == 3
    missing = client.post(f"/api/imports/{batch['id']}/preview", json=body(batch, tag_id=999))
    assert missing.status_code == 409  # already applied


def test_unknown_tag_or_category_is_rejected(client):
    batch = uploaded(client, ["Кава;;;;;"])
    assert client.post(f"/api/imports/{batch['id']}/preview",
                       json=body(batch, tag_id=999)).status_code == 422
    assert client.post(f"/api/imports/{batch['id']}/preview",
                       json=body(batch, category_id=999)).status_code == 422


def test_discard_an_upload_and_history(client):
    batch = uploaded(client, ["Кава;;;;;"])
    listed = client.get("/api/imports").json()
    assert [item["id"] for item in listed] == [batch["id"]]
    assert client.delete(f"/api/imports/{batch['id']}").status_code == 204
    assert client.get(f"/api/imports/{batch['id']}").status_code == 404
    assert list(get_settings().imports_dir.glob("*")) == []


def test_xlsx_upload_end_to_end(client):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Компанія", "Телефон", "Місто", "Instagram"])
    sheet.append(["Барбершоп Борода", "0671234567", "Львів", "@boroda.lviv"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    response = client.post("/api/imports", files={"file": ("leads.xlsx", buffer.getvalue(),
                                                            "application/octet-stream")})
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch["file_kind"] == "xlsx" and batch["mapping"]["3"] == "instagram"
    data = client.post(f"/api/imports/{batch['id']}/apply", json=body(batch)).json()
    lead = client.get(f"/api/crm/leads/{data['rows'][0]['business_id']}").json()
    assert {c["type"] for c in lead["contacts"]} == {"PHONE", "INSTAGRAM"}


def test_import_page_and_lead_card_route(client):
    page = client.get("/leads/import")
    assert page.status_code == 200 and 'id="im-root"' in page.text
    assert page.text.count('aria-current="page"') == 1
    assert '/leads/import" aria-current="true"' in page.text
    lead = create_lead(client, "Кава")
    assert client.get(f"/leads/{lead['id']}").status_code == 200


def test_contacts_have_the_import_source(client):
    batch = uploaded(client, ["Кава;067 123 45 67;;;;"])
    data = client.post(f"/api/imports/{batch['id']}/apply", json=body(batch)).json()
    with factory()() as db:
        contact = db.scalar(select(Contact).where(
            Contact.business_id == data["rows"][0]["business_id"]))
        assert contact.source == "import" and contact.is_primary is True
