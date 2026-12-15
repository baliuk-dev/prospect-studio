from alembic import command
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings
from alembic.script import ScriptDirectory

from tests.helpers import make_alembic_config

STAGE4_TABLES = {
    "geo_places",
    "geo_imports",
    "categories",
    "category_source_tags",
    "category_search_phrases",
}


def table_names(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_revision_0002_is_in_the_chain():
    script = ScriptDirectory.from_config(make_alembic_config("sqlite://"))
    assert script.get_revision("0002").down_revision == "0001"


def test_upgrade_creates_the_stage4_tables(env):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "head")
    assert STAGE4_TABLES <= table_names(url)


def test_default_categories_are_seeded_by_the_migration(env):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "head")

    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            categories = connection.exec_driver_sql("SELECT COUNT(*) FROM categories").scalar()
            custom = connection.exec_driver_sql(
                "SELECT COUNT(*) FROM categories WHERE is_custom = 1"
            ).scalar()
            tags = connection.exec_driver_sql("SELECT COUNT(*) FROM category_source_tags").scalar()
    finally:
        engine.dispose()

    assert categories == 16
    assert custom == 0
    assert tags > 0


def test_downgrade_to_0001_removes_only_the_stage4_tables(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0001")

    names = table_names(url)
    assert not (STAGE4_TABLES & names)
    assert "app_settings" in names


def test_upgrade_after_downgrade_works(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0001")
    command.upgrade(cfg, "head")
    assert STAGE4_TABLES <= table_names(url)


