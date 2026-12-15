from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings
from tests.helpers import make_alembic_config

STAGE6_TABLES = {"website_checks", "website_check_evidence"}
BUSINESS_COLUMNS = {"website_status", "website_confidence", "website_checked_at"}
NOW = "2026-11-03 10:00:00"


def inspect_db(url):
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        columns = {c["name"] for c in inspector.get_columns("businesses")}
        indexes = {i["name"] for i in inspector.get_indexes("businesses")}
        return tables, columns, indexes
    finally:
        engine.dispose()


def run(url, *statements):
    """Execute SQL statements; return the rows of each SELECT (None for others)."""
    engine = create_engine(url)
    results = []
    try:
        with engine.begin() as connection:
            for sql in statements:
                result = connection.execute(text(sql))
                results.append(result.all() if result.returns_rows else None)
    finally:
        engine.dispose()
    return results


def test_revision_0004_follows_0003():
    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0004").down_revision == "0003"
    # One linear chain, no branches.
    assert len(script.get_heads()) == 1


def test_upgrade_creates_stage6_tables_and_business_columns(env):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "head")
    tables, columns, indexes = inspect_db(url)
    assert STAGE6_TABLES <= tables
    assert BUSINESS_COLUMNS <= columns
    assert "ix_businesses_website_status" in indexes

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        check_fks = {fk["referred_table"]: fk["options"].get("ondelete")
                     for fk in inspector.get_foreign_keys("website_checks")}
        evidence_fks = {fk["referred_table"]: fk["options"].get("ondelete")
                        for fk in inspector.get_foreign_keys("website_check_evidence")}
        check_indexes = {i["name"] for i in inspector.get_indexes("website_checks")}
        evidence_indexes = {i["name"] for i in inspector.get_indexes("website_check_evidence")}
    finally:
        engine.dispose()
    assert check_fks == {"businesses": "CASCADE", "jobs": "SET NULL"}
    assert evidence_fks == {"website_checks": "CASCADE"}
    assert {"ix_website_checks_business_id_started_at", "ix_website_checks_status",
            "ix_website_checks_job_id"} <= check_indexes
    assert {"ix_website_check_evidence_check_id",
            "ix_website_check_evidence_classification"} <= evidence_indexes


def test_contacts_table_is_not_duplicated_or_changed(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0003")
    engine = create_engine(url)
    try:
        before = [c["name"] for c in inspect(engine).get_columns("contacts")]
    finally:
        engine.dispose()
    command.upgrade(cfg, "0004")  # migration 0004 itself
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        after = [c["name"] for c in inspector.get_columns("contacts")]
        tables = inspector.get_table_names()
    finally:
        engine.dispose()
    assert after == before
    assert tables.count("contacts") == 1
    assert not [t for t in tables if "contact" in t and t != "contacts"]


def test_upgrade_keeps_existing_stage5_data(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0003")
    run(url,
        "INSERT INTO businesses (id, name, name_normalized, website_url, is_deleted, "
        f"created_at, updated_at) VALUES (1, 'Кава', 'кава', 'https://kava.ua', 0, '{NOW}', '{NOW}')",
        "INSERT INTO contacts (business_id, type, value_raw, value_normalized, source, "
        f"obtained_at, is_primary) VALUES (1, 'PHONE', '067 123 45 67', '+380671234567', "
        f"'osm', '{NOW}', 0)")
    command.upgrade(cfg, "head")
    rows = run(url,
               "SELECT name, website_url, website_status, website_confidence, website_checked_at "
               "FROM businesses",
               "SELECT value_normalized FROM contacts")
    assert rows[0] == [("Кава", "https://kava.ua", None, None, None)]
    assert rows[1] == [("+380671234567",)]


def test_downgrade_to_0003_and_back_keeps_data(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "head")
    run(url,
        "INSERT INTO businesses (id, name, name_normalized, is_deleted, website_status, "
        f"created_at, updated_at) VALUES (1, 'Кава', 'кава', 0, 'UNCERTAIN', '{NOW}', '{NOW}')",
        "INSERT INTO contacts (business_id, type, value_raw, value_normalized, source, "
        f"obtained_at, is_primary) VALUES (1, 'EMAIL', 'a@kava.ua', 'a@kava.ua', 'osm', '{NOW}', 0)",
        "INSERT INTO website_checks (id, business_id, triggered_by, started_at) "
        f"VALUES (1, 1, 'AUTO', '{NOW}')")

    command.downgrade(cfg, "0003")
    tables, columns, indexes = inspect_db(url)
    assert not (STAGE6_TABLES & tables)
    assert not (BUSINESS_COLUMNS & columns)
    assert "ix_businesses_website_status" not in indexes
    assert {"businesses", "contacts", "jobs"} <= tables
    # Recreating businesses in batch mode must not cascade-delete child rows.
    rows = run(url, "SELECT name FROM businesses", "SELECT value_normalized FROM contacts")
    assert rows == [[("Кава",)], [("a@kava.ua",)]]

    command.upgrade(cfg, "head")
    tables, columns, _ = inspect_db(url)
    assert STAGE6_TABLES <= tables
    assert BUSINESS_COLUMNS <= columns

