"""Stage 12.3: faster lead list, dashboard and My Day - the same results as before.

The list may read a page by walking the sort index (likely() hints) or through the score
index; both must give exactly the order of the general query. Counters are reused only
while the data is unchanged (writes of this process, of another process, rollbacks).
Dashboard and CRM summary share one (cached, fresh) count; My Day writes nothing on open.
Migration 0014 adds two indexes and is reversible. No network anywhere."""
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, event, inspect, select, text, update

from app.core.config import Settings, get_settings
from app.database import query_cache
from app.database.session import get_engine, get_session_factory
from app.models import Business
from app.models.scoring import LeadScore
from app.services.crm import leads as lead_service
from app.services.crm.leads import LeadFilters
from tests.crm_data import add_reminder, create_lead, hours, set_status
from tests.helpers import make_alembic_config
from tests.report_data import insert_leads

ROOT = Path(__file__).resolve().parents[1]
STATUSES = ["NEW", "NEW", "NEW", "TO_CONTACT", "CONTACTED", "CLIENT", "REJECTED"]
PRIORITIES = ["LOW", "NORMAL", "NORMAL", "HIGH", "URGENT"]


def mixed_base(count: int = 130) -> list[int]:
    """Leads with many equal sort keys (ties are broken by name and id) and some unscored."""
    ids = insert_leads(count, prefix="Тест", city="Київ")
    base = datetime(2027, 3, 1, 12, 0)
    with get_session_factory()() as db:
        for index, business_id in enumerate(ids):
            db.execute(update(Business).where(Business.id == business_id).values(
                crm_status=STATUSES[index % len(STATUSES)],
                priority=PRIORITIES[index % len(PRIORITIES)],
                city_name=("Київ", "Львів", None)[index % 3],
                updated_at=base + timedelta(hours=index % 17),  # many equal values
                created_at=base - timedelta(days=index % 11)))
        db.execute(update(LeadScore).values(score=LeadScore.business_id % 9 * 10))
        db.execute(LeadScore.__table__.delete().where(LeadScore.business_id.in_(ids[::6])))
        db.commit()
    return ids


def reference_ids(filters: LeadFilters, sort: str, direction: str) -> list[int]:
    """The general query, without hints or the score shortcut (the order of 2.1.0)."""
    with get_session_factory()() as db:
        statement = lead_service.order_by_sort(
            select(Business.id).where(*lead_service.conditions_for(filters)), sort, direction)
        return list(db.scalars(statement))


def page_ids(client, query: str, sort: str, direction: str, offset: int, limit: int = 50):
    response = client.get(f"/api/crm/leads?{query}&sort={sort}&direction={direction}"
                          f"&limit={limit}&offset={offset}")
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]], response.json()["total"]


@pytest.mark.parametrize("walk", [True, False])
def test_every_sort_gives_the_same_pages_with_and_without_the_index_walk(
        client, monkeypatch, walk):
    mixed_base()
    monkeypatch.setattr(lead_service, "_in_order", lambda *args: walk)
    for query, filters in (("", LeadFilters()),
                           ("crm_status=NEW", LeadFilters(crm_status=["NEW"])),
                           ("contact=phone&city=%D0%9A%D0%B8%D1%97%D0%B2",
                            LeadFilters(contact="phone", city="Київ"))):
        for sort in lead_service.SORTS:
            for direction in ("asc", "desc"):
                expected = reference_ids(filters, sort, direction)
                got: list[int] = []
                for offset in range(0, len(expected) + 1, 40):
                    ids, total = page_ids(client, query, sort, direction, offset, limit=40)
                    assert total == len(expected)
                    got.extend(ids)
                assert got == expected, (query, sort, direction)


def test_score_pages_cross_from_scored_to_unscored_leads(client):
    ids = mixed_base(60)
    unscored = set(ids[::6])
    expected = reference_ids(LeadFilters(), "score", "desc")
    assert set(expected[-len(unscored):]) == unscored  # NULLS LAST
    got = []
    for offset in (0, 25, 50):  # the last page holds both kinds
        got.extend(page_ids(client, "", "score", "desc", offset, limit=25)[0])
    assert got == expected


def test_in_order_rule():
    rule = lead_service._in_order
    assert rule("updated", 100_000, 0, 50, 100_000)  # the whole base: walk the index
    assert rule("updated", 100_000, 99_950, 50, 100_000)  # even the last page
    assert rule("name", 3_000, 0, 50, 100_000)  # 3 %: the first page is near
    assert not rule("updated", 3_000, 2_950, 50, 100_000)  # 3 %, last page: too far
    assert not rule("score", 20, 0, 50, 100_000)  # rare matches: lookups are cheaper
    assert rule("city", 60_000, 0, 50, 100_000)  # no index: one pass wins when dense
    assert not rule("city", 5_000, 0, 50, 100_000)
    assert not rule("updated", 0, 0, 50, 0)


def test_unknown_sort_is_rejected_before_counting(client):
    response = client.get("/api/crm/leads?sort=nope")
    assert response.status_code == 422


# ---------- counters: reused only while the data is the same ----------

def counts(client, query: str = "") -> dict:
    response = client.get(f"/api/crm/leads?{query}&limit=1")
    assert response.status_code == 200
    return {"total": response.json()["total"], **response.json()["status_counts"]}


def test_counts_are_reused_for_pages_and_sorts_and_fresh_after_a_change(client):
    lead = create_lead(client, "Кав'ярня «Обрій»")
    insert_leads(5, prefix="Інший")
    first = counts(client)
    before = query_cache.stats()["hits"]
    client.get("/api/crm/leads?sort=name&direction=asc&offset=2")
    assert query_cache.stats()["hits"] > before  # the same numbers, not counted again
    set_status(client, lead["id"], "CLIENT")
    after = counts(client)
    assert after["total"] == first["total"] == 6
    assert after["CLIENT"] == first["CLIENT"] + 1 and after["NEW"] == first["NEW"] - 1


def test_counts_see_a_rollback_and_another_process(client):
    insert_leads(3, prefix="Перший")
    assert counts(client)["total"] == 3
    with get_session_factory()() as db:  # a write that is rolled back changes nothing
        db.execute(update(Business).values(crm_status="CLIENT"))
        db.rollback()
    assert counts(client)["CLIENT"] == 0
    path = get_settings().effective_database_url.removeprefix("sqlite:///")
    other = sqlite3.connect(path)  # another process (the worker, a script) deletes a lead
    other.execute("UPDATE businesses SET is_deleted = 1 WHERE id = "
                  "(SELECT min(id) FROM businesses)")
    other.commit()
    other.close()
    assert counts(client)["total"] == 2


def test_clock_filters_are_counted_every_time(client):
    lead = create_lead(client, "Студія «Вітер»")
    add_reminder(client, lead["id"], datetime.now(timezone.utc) + hours(-2))
    assert counts(client, "action=overdue")["total"] == 1
    before = query_cache.stats()["misses"]
    assert counts(client, "action=overdue")["total"] == 1
    assert query_cache.stats()["misses"] == before  # not even looked up in the cache


def statements_of(callable_):
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", record)
    try:
        callable_()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return statements


def test_turning_a_page_is_a_few_queries(client):
    insert_leads(120, prefix="Сторінка")
    client.get("/api/crm/leads?limit=50")
    statements = statements_of(lambda: client.get("/api/crm/leads?limit=50&offset=50"))
    assert not any("GROUP BY businesses.crm_status" in s for s in statements)  # reused
    assert len(statements) <= 9


def test_queue_ids_total_without_and_with_known_counts(client, monkeypatch):
    ids = insert_leads(12, prefix="Черга")
    with get_session_factory()() as db:
        db.execute(update(Business).where(Business.id.in_(ids[:3]))
                   .values(crm_status="DO_NOT_CONTACT"))
        db.commit()
    url = "/api/crm/leads/ids?sort=name&direction=asc"
    all_ids = client.get(url).json()  # fewer than the limit: the total is the list itself
    assert all_ids["total"] == 12 and not all_ids["truncated"] and len(all_ids["ids"]) == 12
    skipped = client.get(url + "&skip_dnc=true").json()
    assert skipped["total"] == 9 and set(skipped["ids"]) == set(ids[3:])
    monkeypatch.setattr(lead_service, "MAX_BATCH_BUSINESSES", 5)
    for known in (False, True):  # a plain COUNT, then the counts the list has kept
        query_cache.clear_all()
        if known:
            client.get("/api/crm/leads?sort=name&direction=asc")
        statements = statements_of(lambda: client.get(url + "&skip_dnc=true"))
        cut = client.get(url + "&skip_dnc=true").json()
        assert cut == {"ids": skipped["ids"][:5], "total": 9, "truncated": True}
        assert any("count(" in s.lower() for s in statements) is not known
        assert client.get(url).json()["total"] == 12


# ---------- dashboard and summary ----------

def test_dashboard_and_summary_share_one_fresh_count(client):
    insert_leads(4, prefix="Дашборд")
    dashboard = client.get("/api/dashboard?tz_offset=-120").json()
    summary = client.get("/api/crm/summary?tz_offset=-120").json()
    assert dashboard["crm"]["total"] == summary["total"] == 4
    statements = statements_of(lambda: client.get("/api/crm/summary?tz_offset=-120"))
    assert not any("GROUP BY" in s and "businesses.priority" in s for s in statements)
    lead = create_lead(client, "Пекарня «Колосок»")
    set_status(client, lead["id"], "INTERESTED")
    dashboard = client.get("/api/dashboard?tz_offset=-120").json()
    assert dashboard["crm"]["total"] == 5 and dashboard["crm"]["interested"] == 1
    assert client.get("/api/crm/summary").json()["interested"] == 1


def test_dashboard_page_uses_the_browser_time_zone_cookie(client):
    page = client.get("/", cookies={"ps_tz": "-180"})
    assert 'data-tz-offset="-180"' in page.text
    assert client.get("/api/dashboard?tz_offset=-180").json()["tz_offset"] == -180


# ---------- My Day ----------

def test_my_day_writes_nothing_on_open_and_keeps_its_lists(client):
    hot = create_lead(client, "Ресторан «Гарячий»")
    late = create_lead(client, "Кафе «Пізно»")
    add_reminder(client, late["id"], datetime.now(timezone.utc) + hours(-3))
    with get_session_factory()() as db:
        db.execute(update(LeadScore).where(LeadScore.business_id == hot["id"])
                   .values(tier="HOT", score=95))
        db.commit()
    first = client.get("/api/today?tz_offset=-120").json()
    statements = statements_of(lambda: client.get("/api/today?tz_offset=-120"))
    writes = [s for s in statements if not s.lstrip().upper().startswith(("SELECT", "PRAGMA"))]
    assert writes == []
    assert len(statements) <= 12
    again = client.get("/api/today?tz_offset=-120").json()
    assert again == first
    assert [item["lead"]["id"] for item in first["overdue"]] == [late["id"]]
    assert first["counts"]["hot"] == 1 and first["hot"][0]["lead"]["id"] == hot["id"]


# ---------- version ----------

def test_version_2_1_1(client):
    # 2.2.0 (stage 12.4) keeps 2.1.1 and 2.1.0 in the docs; the exact current version is
    # checked in tests/test_stage12_4_pages.py.
    version = Settings(_env_file=None).app_version
    assert tuple(int(part) for part in version.split(".")) >= (2, 1, 1)
    assert client.get("/api/health").json()["version"] == version
    assert version in client.get("/settings").text
    for name in ("README.md", "CHANGELOG.md", "PROJECT_STATUS.md", "PLAN.md", "QA_CHECKLIST.md",
                 "ARCHITECTURE.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "2.1.1" in text and "2.1.0" in text, name


# ---------- migration 0014 ----------

def test_0014_adds_two_indexes_and_is_reversible(env):
    url = get_settings().effective_database_url
    get_settings().ensure_directories()
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0013")
    command.upgrade(cfg, "0014")
    engine = create_engine(url)
    names = {index["name"] for table in ("businesses", "interactions")
             for index in inspect(engine).get_indexes(table)}
    assert {"ix_businesses_updated_at", "ix_interactions_occurred_at"} <= names
    command.downgrade(cfg, "0013")
    engine.dispose()
    names = {index["name"] for table in ("businesses", "interactions")
             for index in inspect(engine).get_indexes(table)}
    assert not names & {"ix_businesses_updated_at", "ix_interactions_occurred_at"}
    command.upgrade(cfg, "head")
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA integrity_check")).scalar() == "ok"
    engine.dispose()
