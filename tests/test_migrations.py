from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from app.core.config import get_settings
from app.database.base import Base
from tests.helpers import make_alembic_config


def test_upgrade_creates_app_settings(env):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "head")

    engine = create_engine(url)
    try:
        assert inspect(engine).has_table("app_settings")
    finally:
        engine.dispose()


def test_downgrade_removes_app_settings(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    engine = create_engine(url)
    try:
        assert not inspect(engine).has_table("app_settings")
    finally:
        engine.dispose()


def test_models_match_migrations(env):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "head")

    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection)
            differences = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    assert differences == []

