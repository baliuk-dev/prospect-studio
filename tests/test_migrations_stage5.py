from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings
from tests.helpers import make_alembic_config

STAGE5_TABLES = {"jobs", "job_events", "businesses", "business_sources", "contacts",
                 "duplicate_candidates"}


def inspect_db(url):
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        return (set(inspector.get_table_names()),
                {c["name"] for c in inspector.get_columns("geo_places")})
    finally:
        engine.dispose()


def test_revision_0003_is_in_the_chain():
    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0003").down_revision == "0002"


def test_upgrade_creates_stage5_tables_and_geo_columns(env):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "head")
    tables, geo_columns = inspect_db(url)
    assert STAGE5_TABLES <= tables
    assert {"lat", "lon", "osm_ref", "osm_checked_at"} <= geo_columns


def test_downgrade_to_0002_and_back(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0002")
    tables, geo_columns = inspect_db(url)
    assert not (STAGE5_TABLES & tables)
    assert "osm_ref" not in geo_columns
    assert "geo_places" in tables and "categories" in tables
    command.upgrade(cfg, "head")
    assert STAGE5_TABLES <= inspect_db(url)[0]

