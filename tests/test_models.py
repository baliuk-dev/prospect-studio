from app.core.config import get_settings
from app.database.session import get_session_factory, init_engine
from app.models import AppSetting


def test_sqlite_pragmas_are_applied(env):
    engine = init_engine(get_settings().effective_database_url)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar().lower() == "wal"


def test_app_setting_roundtrip(migrated_env):
    init_engine(get_settings().effective_database_url)
    factory = get_session_factory()

    with factory() as session:
        session.add(AppSetting(key="theme", value={"mode": "dark"}))
        session.commit()

    with factory() as session:
        item = session.get(AppSetting, "theme")
        assert item is not None
        assert item.value == {"mode": "dark"}

        item.value = {"mode": "light"}
        session.commit()
        session.refresh(item)

        assert item.value == {"mode": "light"}
        assert item.updated_at >= item.created_at

