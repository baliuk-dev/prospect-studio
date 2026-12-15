import pytest
from alembic import command
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.database.session import dispose_engine, get_session_factory, init_engine
from tests.helpers import make_alembic_config


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Isolated settings: temp database, storage and logs."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    # Tests never start the background worker and never call the real Overpass API.
    monkeypatch.setenv("WORKER_ENABLED", "false")
    # Stage 11.1: no background score refresher and no scheduled backups in tests (scores
    # are still recalculated right after each commit; tests call the refresh directly).
    monkeypatch.setenv("SCORING_BACKGROUND", "false")
    monkeypatch.setenv("BACKUP_AUTO", "false")
    # Stage 11.6: a public demo server running on the default port must not leak into tests.
    monkeypatch.setenv("PUBLIC_DEMO_PORT", "59179")
    monkeypatch.delenv("PUBLIC_DEMO_BASE_URL", raising=False)
    # Demo Studio 2.0 stage 2: published sites of tests go to the temporary STORAGE_DIR
    # ("" = the default <STORAGE_DIR>/public_site), never to a PUBLIC_SITE_DIR from a .env.
    monkeypatch.setenv("PUBLIC_SITE_DIR", "")
    # Stage 11.7: the request guard must not depend on ALLOWED_HOSTS from a developer's .env.
    monkeypatch.setenv("ALLOWED_HOSTS", "")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")  # tests never send to a real Telegram chat
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    get_settings.cache_clear()
    dispose_engine()
    yield tmp_path
    dispose_engine()
    get_settings.cache_clear()


@pytest.fixture()
def migrated_env(env):
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "head")
    return env


@pytest.fixture()
def client(migrated_env):
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def db(migrated_env):
    """A database session. Do not combine with the `client` fixture."""
    init_engine(get_settings().effective_database_url)
    with get_session_factory()() as session:
        yield session


