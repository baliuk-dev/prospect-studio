"""Demo Studio (stage 9): migration 0006, an app on an older database, and merging
duplicates that already have demo sites."""
from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select

from app.core.config import get_settings
from app.models import ActivityLog
from app.schemas.demo_studio import DemoCreate
from app.services.deduplication.service import merge_businesses
from app.services.demo_studio import service
from tests.demo_data import create_business, error_code
from tests.helpers import head_revision, make_alembic_config
from tests.test_migrations_stage6 import NOW, inspect_db, run
from tests.verification_jobs_data import add_business

DEMO_TABLES = {"demo_sites", "demo_versions", "demo_assets"}


def test_revision_0006_follows_0005_and_is_the_head():
    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0006").down_revision == "0005"
    assert len(script.get_heads()) == 1
    assert head_revision() >= "0008"  # 0007 (stage 10), 0008 (11.1), 0009+ (11.2+) follow 0006


def test_upgrade_only_adds_tables_and_downgrade_removes_only_them(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0005")
    run(url,
        "INSERT INTO businesses (id, name, name_normalized, is_deleted, website_status, "
        "website_confidence, crm_status, priority, created_at, updated_at) VALUES (1, 'Кава', "
        f"'кава', 0, 'MANUAL_CONFIRMED_NO_WEBSITE', 1.0, 'INTERESTED', 'HIGH', '{NOW}', '{NOW}')")
    tables_before, columns_before, indexes_before = inspect_db(url)

    command.upgrade(cfg, "0007")  # the Demo Studio migrations (0008 adds stage 11.1 tables)
    tables, columns, indexes = inspect_db(url)
    assert tables - tables_before == DEMO_TABLES
    assert columns == columns_before and indexes_before <= indexes
    assert run(url, "SELECT name, crm_status, priority, website_status FROM businesses")[0] == [
        ("Кава", "INTERESTED", "HIGH", "MANUAL_CONFIRMED_NO_WEBSITE")]
    run(url,
        "INSERT INTO demo_sites (id, business_id, title, design_system, category_template, "
        "schema_version, site_spec, revision, created_at, updated_at) VALUES (1, 1, 'Демо', "
        f"'apple_glass', 'cafe', 1, '{{}}', 1, '{NOW}', '{NOW}')")
    assert run(url, "SELECT status, is_public, public_slug FROM demo_sites")[0] == [
        ("DRAFT", 0, None)]

    command.downgrade(cfg, "0005")
    tables_after, columns_after, _ = inspect_db(url)
    assert tables_after == tables_before and columns_after == columns_before
    assert run(url, "SELECT name, crm_status FROM businesses")[0] == [("Кава", "INTERESTED")]


def test_demo_tables_reference_their_owners(migrated_env):
    engine = create_engine(get_settings().effective_database_url)
    try:
        inspector = inspect(engine)
        refs = {table: [(fk["referred_table"], fk["options"].get("ondelete"))
                        for fk in inspector.get_foreign_keys(table)] for table in DEMO_TABLES}
        indexes = {table: {i["name"]: i["unique"] for i in inspector.get_indexes(table)}
                   for table in DEMO_TABLES}
    finally:
        engine.dispose()
    assert refs == {"demo_sites": [("businesses", "CASCADE")],
                    "demo_versions": [("demo_sites", "CASCADE")],
                    "demo_assets": [("demo_sites", "CASCADE")]}
    assert indexes["demo_sites"]["ix_demo_sites_public_slug"] == 1
    assert indexes["demo_versions"]["ix_demo_versions_demo_site_id_version_no"] == 1
    assert indexes["demo_assets"]["ix_demo_assets_filename_stored"] == 1


def test_app_on_an_old_database_explains_the_migration(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0005")
    from app.main import create_app
    with TestClient(create_app()) as client:
        lead = create_business(client)
        for method, path, body in (
                ("get", "/api/demo-studio/demos", None),
                ("get", f"/api/demo-studio/demos?business_id={lead['id']}", None),
                ("post", "/api/demo-studio/demos", {"business_id": lead["id"]}),
                ("get", "/api/demo-studio/demos/1", None)):
            response = getattr(client, method)(path, **({"json": body} if body else {}))
            assert response.status_code == 503, path
            assert error_code(response) == "schema_outdated"
            assert "alembic upgrade head" in response.json()["error"]["message"]
        page = client.get("/demo-studio").text
        assert 'data-ready="0"' in page and "alembic upgrade head" in page
        assert 'id="ds-create-open"' in page and "disabled" in page
        assert client.get(f"/leads/{lead['id']}").status_code == 200
        assert client.get(f"/api/crm/leads/{lead['id']}").status_code == 200
        assert client.get("/api/demo-studio/catalog").status_code == 200


def test_merging_duplicates_moves_their_demos(db):
    keep = add_business(db, "Кава на розі")
    drop = add_business(db, "Кава на розі", phone="+380501112233")
    [demo] = service.create_demos(db, DemoCreate(business_id=drop.id, template="cafe"))
    original_title = demo.title

    merge_businesses(db, keep=keep, drop=drop)
    db.commit()
    db.refresh(demo)
    assert demo.business_id == keep.id and demo.title == original_title
    assert demo.site_spec["business"]["id"] == keep.id
    assert demo.site_spec["business"]["phones"] == ["+380501112233"]  # the demo's own copy
    assert service.parse_spec(demo.site_spec, business_id=keep.id).business.id == keep.id
    moved = db.scalars(select(ActivityLog).where(ActivityLog.business_id == keep.id,
                                                 ActivityLog.entity_type == "demo",
                                                 ActivityLog.action == "moved")).all()
    assert [entry.entity_id for entry in moved] == [demo.id]
    assert service.list_demos(db, business_id=drop.id).total == 0
    assert service.list_demos(db, business_id=keep.id).total == 1


def test_merge_works_without_the_demo_tables(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0005")
    from app.database.session import get_session_factory, init_engine
    init_engine(settings.effective_database_url)
    with get_session_factory()() as db:
        keep = add_business(db, "Кава")
        drop = add_business(db, "Кава", phone="+380501112233")
        merge_businesses(db, keep=keep, drop=drop)
        db.commit()
        assert drop.merged_into_id == keep.id
        assert service.demo_tables_ready(db) is False
