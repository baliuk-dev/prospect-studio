import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_log_level_is_normalised(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "debug")
    assert Settings(_env_file=None).log_level == "DEBUG"


def test_invalid_log_level_is_rejected(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "loud")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_invalid_port_is_rejected(monkeypatch):
    monkeypatch.setenv("PORT", "70000")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_default_database_url_lives_in_storage(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "data"))
    settings = Settings(_env_file=None)
    assert settings.effective_database_url.startswith("sqlite:///")
    assert settings.effective_database_url.endswith("data/prospect.db")


def test_ensure_directories_creates_storage_tree(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("LOG_DIR", raising=False)
    settings = Settings(_env_file=None)
    settings.ensure_directories()
    for name in ("demos", "uploads", "exports", "logs"):
        assert (tmp_path / "data" / name).is_dir()

