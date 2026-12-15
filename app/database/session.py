"""Engine and session management (SQLite now, PostgreSQL-ready)."""
from typing import Iterator, Optional

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker] = None


def create_db_engine(database_url: str, echo: bool = False) -> Engine:
    is_sqlite = database_url.startswith("sqlite")
    kwargs: dict = {}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}

    engine = create_engine(database_url, echo=echo, **kwargs)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    return engine


def init_engine(database_url: str, echo: bool = False) -> Engine:
    """Create the global engine and session factory (replaces any previous one)."""
    global _engine, _session_factory
    from app.database import query_cache
    from app.services.scoring import tracking  # late import: no model imports at load time

    tracking.install()
    query_cache.install()
    dispose_engine()
    _engine = create_db_engine(database_url, echo=echo)
    _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("Database engine is not initialised. Call init_engine() first.")
    return _engine


def get_session_factory() -> sessionmaker:
    if _session_factory is None:
        raise RuntimeError("Database engine is not initialised. Call init_engine() first.")
    return _session_factory


def dispose_engine() -> None:
    global _engine, _session_factory
    from app.database import query_cache

    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
    query_cache.clear_all()  # a restore swaps the file; tests switch databases


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()

