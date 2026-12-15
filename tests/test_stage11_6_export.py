"""Stage 11.6: sheet «Демо-сайти» of the lead export — demos of the exported leads with the
state of their public page, views and client feedback; works on a 0012 database too."""
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.database.session import get_session_factory
from tests.demo_data import create_business, create_demo, detail, save
from tests.helpers import make_alembic_config
from tests.report_data import column, export, key_values, rows, workbook


def sql(statement: str, **params) -> None:
    with get_session_factory()() as db:
        db.execute(text(statement), params)
        db.commit()


def demo_sheet(client, **body):
    wb = workbook(export(client, {"mode": "all", "sheets": ["demos", "summary"], **body}))
    assert wb.sheetnames == ["Демо-сайти", "Підсумок"]
    return wb["Демо-сайти"], key_values(wb["Підсумок"])


def test_demos_sheet_lists_publication_views_and_feedback(client):
    first = create_business(client, "Кав'ярня «Ранок»")
    other = create_business(client, "Квіти «Ромашка»", phone="+380671234599")
    published = create_demo(client, first["id"])
    draft = create_demo(client, first["id"])
    create_demo(client, other["id"])
    response = client.post(f"/api/demo-studio/demos/{published['id']}/publication")
    assert response.status_code == 200, response.text
    url = response.json()["url"]
    sql("UPDATE demo_publications SET views_count = 7")
    sql("INSERT INTO demo_feedback (remote_uid, publication_id, demo_site_id, business_id, "
        "reaction, received_at, imported_at, status) VALUES "
        "('u1', 1, :demo, :lead, 'LIKE', '2026-01-01 10:00:00', '2026-01-01 10:00:00', 'NEW'),"
        "('u2', 1, :demo, :lead, 'CHANGES', '2026-01-02 10:00:00', '2026-01-02 10:00:00', "
        "'ACCEPTED'),"
        "('u3', 1, :demo, :lead, 'NO', '2026-01-03 10:00:00', '2026-01-03 10:00:00', 'SPAM')",
        demo=published["id"], lead=first["id"])
    current = detail(client, published["id"])
    current["site_spec"]["meta"]["title"] = "Новий заголовок"  # the page is now outdated
    assert save(client, published["id"], current["site_spec"],
                current["revision"]).status_code == 200

    sheet, summary = demo_sheet(client)
    table = rows(sheet)
    assert table[0][:4] == ("ID бізнесу", "Назва бізнесу", "ID демо", "Назва демо")
    by_demo = {row[2]: dict(zip(table[0], row)) for row in table[1:]}
    assert len(by_demo) == 3
    page = by_demo[published["id"]]
    assert page["Публічна сторінка"] == "Опубліковано (є новіші зміни)"
    assert page["Адреса сторінки"] == url and page["Переглядів"] == 7
    assert page["Відгуків"] == 2 and page["Остання реакція"] == "Є побажання"  # spam skipped
    assert page["Дизайн"] and page["Назва бізнесу"] == "Кав'ярня «Ранок»"
    assert by_demo[draft["id"]]["Публічна сторінка"] == "Не опубліковано"
    assert by_demo[draft["id"]]["Адреса сторінки"] is None
    assert summary["Демо-сайтів"] == 3

    selected, summary = demo_sheet(client, mode="selected", business_ids=[other["id"]])
    assert column(selected, "Назва бізнесу") == ["Квіти «Ромашка»"]
    assert summary["Демо-сайтів"] == 1

    assert client.delete(f"/api/demo-studio/demos/{published['id']}/publication").status_code \
        == 200
    sheet, _ = demo_sheet(client)
    unpublished = {row[2]: row for row in rows(sheet)[1:]}[published["id"]]
    assert "Знято з публікації" in unpublished and url not in unpublished


def test_demos_sheet_on_a_0012_database(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0012")
    from app.main import create_app

    with TestClient(create_app()) as client:
        lead = create_business(client)
        create_demo(client, lead["id"])
        sheet, summary = demo_sheet(client)
        body = rows(sheet)[1:]
        assert len(body) == 1 and body[0][8] == "Потрібне оновлення бази (1.6.0)"
        assert body[0][9] is None and summary["Демо-сайтів"] == 1
