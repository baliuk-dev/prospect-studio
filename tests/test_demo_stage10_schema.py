"""Stage 10: migration 0007 (history, client links, hidden photos) on a stage 9 database,
an app on a 0006 database, merging duplicates there. No network."""
import json

from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings
from app.services.deduplication.service import merge_businesses
from app.services.demo_studio import service
from app.services.demo_studio.history import content_hash
from tests.demo_data import create_business, error_code
from tests.helpers import head_revision, make_alembic_config
from tests.test_migrations_stage6 import NOW, run
from tests.verification_jobs_data import add_business

SPEC_A = {"title": "Перша", "sections": [], "business": {"id": 1, "name": "Кава"}}
SPEC_B = {"title": "Змінена", "sections": [], "business": {"id": 1, "name": "Кава"}}
NEW_COLUMNS = {"demo_versions": {"kind", "content_hash", "revision", "restored_from"},
               "demo_sites": {"public_created_at", "public_disabled_at"},
               "demo_assets": {"deleted_at"}}


def columns(url) -> dict:
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        return {table: {c["name"] for c in inspector.get_columns(table)}
                for table in ("businesses", "interactions", "activity_log", *NEW_COLUMNS)}
    finally:
        engine.dispose()


def stage9_data(url) -> None:
    """A business with CRM data and four stage 9 demos: unedited, edited after creation,
    a copy, and one without any version."""
    a, b = json.dumps(SPEC_A, ensure_ascii=False), json.dumps(SPEC_B, ensure_ascii=False)
    demo = ("INSERT INTO demo_sites (id, business_id, title, design_system, category_template,"
            " schema_version, site_spec, revision, created_at, updated_at) VALUES ")
    version = ("INSERT INTO demo_versions (demo_site_id, version_no, site_spec, note, "
               "created_at) VALUES ")
    run(url,
        "INSERT INTO businesses (id, name, name_normalized, is_deleted, website_status, "
        "website_confidence, crm_status, priority, created_at, updated_at) VALUES (1, 'Кава', "
        f"'кава', 0, 'MANUAL_CONFIRMED_NO_WEBSITE', 1.0, 'INTERESTED', 'HIGH', '{NOW}', '{NOW}')",
        "INSERT INTO interactions (business_id, kind, text, occurred_at, created_at, "
        f"updated_at) VALUES (1, 'NOTE', 'Секретна нотатка', '{NOW}', '{NOW}', '{NOW}')",
        f"{demo}(1, 1, 'Без змін', 'apple_glass', 'cafe', 1, '{a}', 1, '{NOW}', '{NOW}')",
        f"{demo}(2, 1, 'Змінене', 'apple_glass', 'cafe', 1, '{b}', 3, '{NOW}', '{NOW}')",
        f"{demo}(3, 1, 'Копія', 'apple_glass', 'cafe', 1, '{a}', 1, '{NOW}', '{NOW}')",
        f"{demo}(4, 1, 'Без версій', 'apple_glass', 'cafe', 1, '{b}', 2, '{NOW}', '{NOW}')",
        f"{version}(1, 1, '{a}', 'Початкова генерація', '{NOW}')",
        f"{version}(2, 1, '{a}', 'Початкова генерація', '{NOW}')",
        f"{version}(3, 1, '{a}', 'Копія демо «Без змін»', '{NOW}')")


def history(url) -> dict:
    rows = run(url, "SELECT demo_site_id, version_no, kind, note, content_hash, revision "
                    "FROM demo_versions ORDER BY demo_site_id, version_no")[0]
    result: dict = {}
    for demo_id, number, kind, note, digest, revision in rows:
        result.setdefault(demo_id, []).append((number, kind, note, digest, revision))
    return result


def crm_state(url):
    return run(url, "SELECT id, name, crm_status, priority, website_status FROM businesses",
               "SELECT business_id, kind, text FROM interactions",
               "SELECT count(*) FROM activity_log")


def test_revision_0007_follows_0006_and_0008_is_the_head():
    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0007").down_revision == "0006"
    assert script.get_revision("0008").down_revision == "0007"  # stage 11.1
    # stage 11.2+ adds newer revisions on top of 0008
    assert len(script.get_heads()) == 1 and head_revision() >= "0008"


def test_upgrade_adds_columns_and_a_snapshot_of_each_edited_demo(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0006")
    stage9_data(url)
    before_columns, before_crm = columns(url), crm_state(url)

    command.upgrade(cfg, "head")
    after_columns = columns(url)
    # stage 11.3 (0010) adds channel / direction / outcome to interactions; nothing else
    # in these CRM tables changes.
    later = {"interactions": {"channel", "direction", "outcome"}}
    for table in ("businesses", "interactions", "activity_log"):
        assert after_columns[table] - before_columns[table] == later.get(table, set())
        assert before_columns[table] <= after_columns[table]
    for table, added in NEW_COLUMNS.items():
        assert after_columns[table] - before_columns[table] == added
    assert crm_state(url) == before_crm

    a, b = content_hash(SPEC_A), content_hash(SPEC_B)
    initial = "Початкова версія — Stage 9"
    assert history(url) == {
        1: [(1, "generated", "Початкова генерація", a, None)],
        2: [(1, "generated", "Початкова генерація", a, None), (2, "initial", initial, b, 3)],
        3: [(1, "duplicate", "Копія демо «Без змін»", a, None)],
        4: [(1, "initial", initial, b, 2)],
    }
    assert run(url, "SELECT id, revision, public_slug, is_public, public_created_at "
                    "FROM demo_sites ORDER BY id")[0] == [
        (1, 1, None, 0, None), (2, 3, None, 0, None), (3, 1, None, 0, None),
        (4, 2, None, 0, None)]

    # A restore made on 1.0 (its kind and source come back from the note after a cycle).
    run(url, "INSERT INTO demo_versions (demo_site_id, version_no, site_spec, note, created_at,"
             f" kind, content_hash, revision, restored_from) VALUES (2, 3, '{json.dumps(SPEC_A)}',"
             f" 'Відновлено версію 1', '{NOW}', 'restore', '{a}', 4, 1)",
        f"UPDATE demo_sites SET site_spec = '{json.dumps(SPEC_A)}', revision = 4 WHERE id = 2")

    # Down and up again: the added columns go and come back, nothing is duplicated, the
    # versions (also the snapshots) and the CRM data stay.
    command.downgrade(cfg, "0006")
    assert columns(url) == before_columns
    assert run(url, "SELECT count(*) FROM demo_versions")[0] == [(6,)]
    assert crm_state(url) == before_crm
    command.upgrade(cfg, "head")
    assert [len(v) for v in history(url).values()] == [1, 3, 1, 1]
    assert history(url)[2][1][1] == "initial"
    assert run(url, "SELECT kind, restored_from FROM demo_versions "
                    "WHERE demo_site_id = 2 AND version_no = 3")[0] == [("restore", 1)]


def test_the_app_on_a_0006_database_explains_the_migration(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0006")
    from app.main import create_app
    with TestClient(create_app()) as client:
        lead = create_business(client)
        for method, path in (("get", "/api/demo-studio/demos"),
                             ("get", "/api/demo-studio/demos/1/versions"),
                             ("get", "/api/demo-studio/demos/1/share"),
                             ("get", "/api/demo-studio/demos/1/export")):
            response = getattr(client, method)(path)
            assert response.status_code == 503, path
            assert error_code(response) == "schema_outdated"
            assert "1.0.0" in response.json()["error"]["message"]
            assert "alembic upgrade head" in response.json()["error"]["message"]
        page = client.get("/demo-studio").text
        assert 'data-ready="0"' in page and "alembic upgrade head" in page
        public = client.get("/p/" + "a" * 43)
        assert public.status_code == 404 and "Посилання недоступне" in public.text
        assert client.get(f"/leads/{lead['id']}").status_code == 200
        assert client.get(f"/api/crm/leads/{lead['id']}").status_code == 200


def test_merging_duplicates_works_on_a_0006_database(env):
    settings = get_settings()
    settings.ensure_directories()
    url = settings.effective_database_url
    command.upgrade(make_alembic_config(url), "0006")
    from app.database.session import get_session_factory, init_engine
    init_engine(url)
    with get_session_factory()() as db:
        keep = add_business(db, "Кава")
        drop = add_business(db, "Кава", phone="+380501112233")
        db.commit()
        spec = json.dumps({**SPEC_A, "business": {"id": drop.id, "name": "Кава"}})
        run(url, "INSERT INTO demo_sites (id, business_id, title, design_system, "
                 "category_template, schema_version, site_spec, revision, created_at, "
                 f"updated_at) VALUES (7, {drop.id}, 'Демо', 'apple_glass', 'cafe', 1, "
                 f"'{spec}', 1, '{NOW}', '{NOW}')")
        assert service.demo_tables_ready(db) is False
        merge_businesses(db, keep=keep, drop=drop)
        db.commit()
        assert drop.merged_into_id == keep.id
    [[(business_id, stored)]] = run(url, "SELECT business_id, site_spec FROM demo_sites")
    assert business_id == keep.id and json.loads(stored)["business"]["id"] == keep.id
