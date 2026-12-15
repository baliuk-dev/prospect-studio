"""Migration 0005 (CRM): keeps every existing row and can be rolled back to 0004."""
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings
from tests.helpers import head_revision, make_alembic_config
from tests.test_migrations_stage6 import NOW, inspect_db, run

CRM_TABLES = {"interactions", "reminders", "activity_log"}
CRM_COLUMNS = {"crm_status", "priority"}


def test_revision_0005_follows_0004():
    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0005").down_revision == "0004"
    assert len(script.get_heads()) == 1
    assert head_revision() >= "0008"  # 0006 (stage 9), 0007 (stage 10), 0008 (11.1), 0009+


def test_upgrade_keeps_stage6_data_and_sets_defaults(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0004")
    run(url,
        "INSERT INTO businesses (id, name, name_normalized, is_deleted, website_status, "
        "website_confidence, created_at, updated_at) VALUES (1, 'Кава', 'кава', 0, "
        f"'MANUAL_CONFIRMED_NO_WEBSITE', 1.0, '{NOW}', '{NOW}')",
        "INSERT INTO contacts (business_id, type, value_raw, value_normalized, source, "
        f"obtained_at, is_primary) VALUES (1, 'PHONE', '067 123 45 67', '+380671234567', "
        f"'osm', '{NOW}', 1)",
        "INSERT INTO website_checks (id, business_id, triggered_by, status, started_at) "
        f"VALUES (1, 1, 'MANUAL', 'MANUAL_CONFIRMED_NO_WEBSITE', '{NOW}')")

    command.upgrade(cfg, "head")
    tables, columns, indexes = inspect_db(url)
    assert CRM_TABLES <= tables
    assert CRM_COLUMNS <= columns
    assert {"ix_businesses_crm_status_priority", "ix_businesses_priority"} <= indexes
    rows = run(url,
               "SELECT name, crm_status, priority, website_status, website_confidence "
               "FROM businesses",
               "SELECT value_normalized, is_primary, deleted_at FROM contacts",
               "SELECT status FROM website_checks")
    assert rows[0] == [("Кава", "NEW", "MEDIUM", "MANUAL_CONFIRMED_NO_WEBSITE", 1.0)]
    assert rows[1] == [("+380671234567", 1, None)]
    assert rows[2] == [("MANUAL_CONFIRMED_NO_WEBSITE",)]

    # New rows get the defaults from the database too (not only from the ORM).
    run(url, "INSERT INTO businesses (id, name, name_normalized, is_deleted, created_at, "
             f"updated_at) VALUES (2, 'Інший', 'інший', 0, '{NOW}', '{NOW}')")
    assert run(url, "SELECT crm_status, priority FROM businesses WHERE id = 2")[0] == [
        ("NEW", "MEDIUM")]


def test_crm_tables_reference_businesses(migrated_env):
    engine = create_engine(get_settings().effective_database_url)
    try:
        inspector = inspect(engine)
        for table in CRM_TABLES:
            fks = inspector.get_foreign_keys(table)
            assert [(fk["referred_table"], fk["options"].get("ondelete")) for fk in fks] == [
                ("businesses", "CASCADE")], table
        reminder_indexes = {i["name"] for i in inspector.get_indexes("reminders")}
        assert {"ix_reminders_is_done_due_at",
                "ix_reminders_business_id_is_done_due_at"} <= reminder_indexes
        contact_columns = [c["name"] for c in inspector.get_columns("contacts")]
    finally:
        engine.dispose()
    assert contact_columns[-1] == "deleted_at"


def test_contacts_table_only_gains_deleted_at(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0004")
    engine = create_engine(url)
    try:
        before = [c["name"] for c in inspect(engine).get_columns("contacts")]
    finally:
        engine.dispose()
    command.upgrade(cfg, "0005")
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        after = [c["name"] for c in inspector.get_columns("contacts")]
        tables = inspector.get_table_names()
    finally:
        engine.dispose()
    assert after == [*before, "deleted_at"]
    assert not [t for t in tables if "contact" in t and t != "contacts"]


def test_downgrade_to_0004_and_back_keeps_data(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "head")
    run(url,
        "INSERT INTO businesses (id, name, name_normalized, is_deleted, website_status, "
        f"crm_status, priority, created_at, updated_at) VALUES (1, 'Кава', 'кава', 0, "
        f"'UNCERTAIN', 'CLIENT', 'HIGH', '{NOW}', '{NOW}')",
        "INSERT INTO contacts (business_id, type, value_raw, value_normalized, source, "
        "obtained_at, is_primary) VALUES "
        f"(1, 'EMAIL', 'a@kava.ua', 'a@kava.ua', 'osm', '{NOW}', 0)",
        "INSERT INTO website_checks (id, business_id, triggered_by, started_at) "
        f"VALUES (1, 1, 'AUTO', '{NOW}')",
        "INSERT INTO interactions (business_id, kind, text, occurred_at, created_at, updated_at) "
        f"VALUES (1, 'CALL', 'Дзвінок', '{NOW}', '{NOW}', '{NOW}')")

    command.downgrade(cfg, "0004")
    tables, columns, indexes = inspect_db(url)
    assert not (CRM_TABLES & tables)
    assert not (CRM_COLUMNS & columns)
    assert "ix_businesses_crm_status_priority" not in indexes
    # Recreating businesses in batch mode must not cascade-delete child rows.
    rows = run(url, "SELECT name, website_status FROM businesses",
               "SELECT value_normalized FROM contacts", "SELECT id FROM website_checks")
    assert rows == [[("Кава", "UNCERTAIN")], [("a@kava.ua",)], [(1,)]]

    command.upgrade(cfg, "head")
    rows = run(url, "SELECT crm_status, priority FROM businesses",
               "SELECT deleted_at FROM contacts")
    assert rows == [[("NEW", "MEDIUM")], [(None,)]]
