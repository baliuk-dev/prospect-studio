"""Shared helpers for the stage 8 tests (Excel export and reports). No network."""
import io
import re
import zipfile
from datetime import datetime

import openpyxl

from app.database.session import get_session_factory
from app.models import Business, Contact
from app.models.business import ContactType
from app.services.deduplication.normalize import normalize_name

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def workbook(response) -> openpyxl.Workbook:
    assert response.status_code == 200, response.text[:500]
    assert response.headers["content-type"].startswith(XLSX)
    return openpyxl.load_workbook(io.BytesIO(response.content))


def rows(sheet) -> list[tuple]:
    return list(sheet.iter_rows(values_only=True))


def body_rows(sheet) -> list[tuple]:
    """Data rows of a table sheet (without the header row)."""
    return rows(sheet)[1:]


def column(sheet, header: str) -> list:
    table = rows(sheet)
    index = table[0].index(header)
    return [row[index] for row in table[1:]]


def key_values(sheet) -> dict:
    """{label: value} of a key-value sheet (summary, overview)."""
    return {row[0]: row[1] for row in rows(sheet) if row and row[0] is not None}


def sheet_xml(response) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return {name: archive.read(name).decode("utf-8") for name in archive.namelist()
                if re.match(r"xl/worksheets/sheet\d+\.xml$", name)}


def export(client, body=None, **params):
    return client.post("/api/exports/leads", params=params, json=body or {"mode": "all"})


def insert_leads(count: int, *, prefix="Лід", city="Київ", region="Київська", phone=True,
                 **fields) -> list[int]:
    """Many live businesses at once, straight into the database (fast)."""
    ids = []
    with get_session_factory()() as db:
        for index in range(count):
            name = f"{prefix} {index:05d}"
            business = Business(name=name, name_normalized=normalize_name(name),
                                city_name=city, region_name=region, **fields)
            db.add(business)
            db.flush()
            if phone:
                number = f"+38067{index:07d}"
                db.add(Contact(business_id=business.id, type=ContactType.PHONE,
                               value_raw=number, value_normalized=number, source="manual",
                               is_primary=True))
            ids.append(business.id)
        db.commit()
    return ids


def update_business(business_id: int, **fields) -> None:
    with get_session_factory()() as db:
        business = db.get(Business, business_id)
        for name, value in fields.items():
            setattr(business, name, value)
        db.commit()


def set_created(business_id: int, when: datetime) -> None:
    update_business(business_id, created_at=when)
