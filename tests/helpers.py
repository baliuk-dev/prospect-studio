from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core.config import BASE_DIR


def make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    return cfg


def head_revision() -> str:
    """The newest migration revision, so tests do not hard-code it."""
    cfg = make_alembic_config("sqlite://")
    return ScriptDirectory.from_config(cfg).get_current_head()

