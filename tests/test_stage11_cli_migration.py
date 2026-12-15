"""Stage 11.1: the backup command line (scripts/backup.py), the automatic backup before
a migration (migrations/env.py) and migration 0008 (additive, reversible, keeps data)."""
import io
import os
import shutil
import socket
import sqlite3
import subprocess
import sys

import pytest
from alembic import command

from app.core.config import BASE_DIR, get_settings
from app.services.backups import archive
from app.services.backups.archive import BackupError
from tests.helpers import head_revision, make_alembic_config
from tests.test_migrations_stage6 import NOW, inspect_db, run

NEW_TABLES = {"lead_scores", "tags", "business_tags", "saved_views"}
NEW_INDEX = "ix_activity_log_entity_type_entity_id"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def add_lead(url, lead_id, name):
    run(url,
        "INSERT INTO businesses (id, name, name_normalized, is_deleted, website_status, "
        f"crm_status, priority, created_at, updated_at) VALUES ({lead_id}, '{name}', "
        f"'{name.lower()}', 0, 'MANUAL_CONFIRMED_NO_WEBSITE', 'CLIENT', 'HIGH', '{NOW}', "
        f"'{NOW}')",
        "INSERT INTO contacts (business_id, type, value_raw, value_normalized, source, "
        f"obtained_at, is_primary) VALUES ({lead_id}, 'PHONE', '067 123 45 6{lead_id}', "
        f"'+38067123456{lead_id}', 'osm', '{NOW}', 1)",
        "INSERT INTO interactions (business_id, kind, text, occurred_at, created_at, "
        f"updated_at) VALUES ({lead_id}, 'CALL', 'Дзвінок', '{NOW}', '{NOW}', '{NOW}')")


def activity_indexes(url) -> set:
    from sqlalchemy import create_engine, inspect

    engine = create_engine(url)
    try:
        return {index["name"] for index in inspect(engine).get_indexes("activity_log")}
    finally:
        engine.dispose()


def lead_names(url) -> list[str]:
    return [row[0] for row in run(url, "SELECT name FROM businesses ORDER BY name")[0]]


def revision(url) -> str:
    return run(url, "SELECT version_num FROM alembic_version")[0][0][0]


def backups(kind=None) -> list:
    return [item for item in archive.list_dir(get_settings().backups_dir)
            if kind is None or item.kind == kind]


@pytest.fixture()
def cli(migrated_env, monkeypatch):
    port = free_port()
    monkeypatch.setenv("PORT", str(port))
    get_settings.cache_clear()
    environment = dict(os.environ, PYTHONIOENCODING="utf-8", PORT=str(port))

    def call(*args, stdin=None):
        result = subprocess.run([sys.executable, str(BASE_DIR / "scripts" / "backup.py"), *args],
                                cwd=str(BASE_DIR), env=environment, input=stdin,
                                capture_output=True, text=True, encoding="utf-8", timeout=120)
        return result.returncode, result.stdout + result.stderr

    call.port = port
    call.url = get_settings().effective_database_url
    return call


# --- scripts/backup.py -------------------------------------------------------------------

def test_cli_create_list_and_check(cli, tmp_path):
    add_lead(cli.url, 1, "Кава")
    code, out = cli("create", "--no-uploads", "--note", "з консолі")
    assert code == 0, out
    assert "Створено:" in out and "1 лідів" in out
    [item] = backups()
    assert item.kind == "manual" and item.manifest["note"] == "з консолі"
    assert item.manifest["uploads"]["included"] is False

    code, out = cli("list")
    assert code == 0 and item.name in out and "Вручну" in out

    code, out = cli("check", item.name)
    assert code == 0 and "Копія в порядку" in out and head_revision() in out
    code, out = cli("check", str(item.path))
    assert code == 0, out

    garbage = tmp_path / "garbage.zip"
    garbage.write_bytes(b"not a zip")
    code, out = cli("check", str(garbage))
    assert code == 1 and "пошкоджена" in out
    code, out = cli("check", "prospect-20200101-000000-manual.zip")
    assert code == 2 and "не знайдено" in out


def test_cli_list_without_backups(cli):
    code, out = cli("list")
    assert code == 0 and "Резервних копій немає" in out


def test_cli_restore_asks_for_confirmation(cli):
    add_lead(cli.url, 1, "Кава")
    assert cli("create")[0] == 0
    [item] = backups()
    add_lead(cli.url, 2, "Барбершоп")

    code, out = cli("restore", item.name, stdin="ні\n")
    assert code == 1 and "Скасовано" in out
    assert lead_names(cli.url) == ["Барбершоп", "Кава"] and len(backups()) == 1

    code, out = cli("restore", item.name, stdin="ВІДНОВИТИ\n")
    assert code == 0, out
    assert "Готово: відновлено" in out and "Попередній стан збережено" in out
    assert lead_names(cli.url) == ["Кава"]
    [pre] = backups("pre-restore")
    assert pre.manifest["counts"]["leads"] == 2

    # The pre-restore copy undoes the restore the same way.
    code, out = cli("restore", pre.name, "--yes")
    assert code == 0, out
    assert lead_names(cli.url) == ["Барбершоп", "Кава"]
    with sqlite3.connect(get_settings().sqlite_path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_cli_restore_refuses_while_the_app_runs(cli):
    add_lead(cli.url, 1, "Кава")
    assert cli("create")[0] == 0
    [item] = backups()
    with socket.socket() as server:
        server.bind(("127.0.0.1", cli.port))
        server.listen()
        code, out = cli("restore", item.name, "--yes")
    assert code == 3 and "Застосунок зараз працює" in out

    holder = sqlite3.connect(get_settings().sqlite_path, timeout=0)
    try:
        holder.execute("BEGIN IMMEDIATE")
        code, out = cli("restore", item.name, "--yes")
    finally:
        holder.rollback()
        holder.close()
    assert code == 3 and "використовується" in out
    assert len(backups()) == 1


def test_cli_restore_of_a_file_from_elsewhere(cli, tmp_path):
    add_lead(cli.url, 1, "Кава")
    assert cli("create")[0] == 0
    [item] = backups()
    outside = tmp_path / "flash drive"
    outside.mkdir()
    copy = outside / "моя копія.zip"
    shutil.copy(item.path, copy)
    item.path.unlink()
    add_lead(cli.url, 2, "Барбершоп")

    code, out = cli("restore", str(copy), "--yes")
    assert code == 0, out
    assert "Файл перевірено і скопійовано" in out
    assert lead_names(cli.url) == ["Кава"]
    assert sorted(i.kind for i in backups()) == ["pre-restore", "uploaded"]
    assert copy.exists()  # the user's file is not moved

    bad = outside / "bad.zip"
    bad.write_bytes(b"zip?")
    code, out = cli("restore", str(bad), "--yes")
    assert code == 1 and "Помилка" in out
    code, out = cli("restore", str(outside / "missing.zip"), "--yes")
    assert code != 0 and "не знайдено" in out


def test_cli_restore_into_a_new_installation(cli):
    settings = get_settings()
    add_lead(cli.url, 1, "Кава")
    demo = settings.uploads_dir / "demo" / "1"
    demo.mkdir(parents=True)
    (demo / "a.jpg").write_bytes(b"jpg")
    assert cli("create")[0] == 0
    from app.database.session import dispose_engine

    dispose_engine()
    for suffix in ("", "-wal", "-shm"):
        path = settings.sqlite_path.with_name(settings.sqlite_path.name + suffix)
        path.unlink(missing_ok=True)
    shutil.rmtree(settings.uploads_dir)

    code, out = cli("restore", backups()[0].name, "--yes")
    assert code == 0, out
    assert "базу створено з копії" in out
    assert lead_names(cli.url) == ["Кава"] and revision(cli.url) == head_revision()
    assert (demo / "a.jpg").read_bytes() == b"jpg"


# --- the backup before a migration -------------------------------------------------------

def test_upgrade_of_a_database_with_data_makes_a_backup_first(env, capsys):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "0007")
    add_lead(url, 1, "Кава")
    capsys.readouterr()
    command.upgrade(make_alembic_config(url), "head")
    [item] = backups()
    assert item.kind == "pre-migration"
    assert item.manifest["alembic_revision"] == "0007"
    assert item.manifest["counts"] == {"leads": 1, "contacts": 1, "interactions": 1,
                                       "reminders": 0, "demo_sites": 0}
    assert "Перед міграцією з 0007" in item.manifest["note"]
    assert str(item.path) in capsys.readouterr().out
    # The copy restores the data as it was before the upgrade.
    db = env / "pre.db"
    archive.extract_db(item.path, db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0007"
        assert conn.execute("SELECT name FROM businesses").fetchall() == [("Кава",)]

    # Already up to date: nothing to protect, no new copy.
    command.upgrade(make_alembic_config(url), "head")
    assert len(backups()) == 1
    # A downgrade changes the database too: a copy is made first.
    command.downgrade(make_alembic_config(url), "0007")
    assert [i.manifest["alembic_revision"] for i in backups()] == [head_revision(), "0007"]


def test_no_backup_for_a_new_database(env):
    command.upgrade(make_alembic_config(get_settings().effective_database_url), "head")
    assert backups() == []


def test_backup_before_migration_can_be_switched_off(env, monkeypatch):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "0007")
    add_lead(url, 1, "Кава")
    monkeypatch.setenv("BACKUP_BEFORE_MIGRATION", "false")
    get_settings.cache_clear()
    command.upgrade(make_alembic_config(url), "head")
    assert backups() == [] and revision(url) == head_revision()


def test_the_caller_can_skip_the_backup(env):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "0007")
    add_lead(url, 1, "Кава")
    cfg = make_alembic_config(url)
    cfg.attributes["skip_backup"] = True
    command.upgrade(cfg, "head")
    assert backups() == []


def test_the_migration_does_not_run_when_the_backup_fails(env, monkeypatch):
    url = get_settings().effective_database_url
    command.upgrade(make_alembic_config(url), "0007")
    add_lead(url, 1, "Кава")

    def failing(*args, **kwargs):
        raise BackupError("Немає місця на диску")

    monkeypatch.setattr(archive, "create_backup", failing)
    with pytest.raises(SystemExit) as caught:
        command.upgrade(make_alembic_config(url), "head")
    assert "Міграцію НЕ виконано" in str(caught.value)
    assert "Немає місця на диску" in str(caught.value)
    assert revision(url) == "0007" and lead_names(url) == ["Кава"]
    tables, _, _ = inspect_db(url)
    assert not (NEW_TABLES & tables)


def test_a_backup_of_a_database_outside_storage_goes_next_to_it(env, tmp_path):
    other = tmp_path / "elsewhere" / "other.db"
    other.parent.mkdir()
    url = f"sqlite:///{other.as_posix()}"
    command.upgrade(make_alembic_config(url), "0007")
    add_lead(url, 1, "Кава")
    command.upgrade(make_alembic_config(url), "head")
    assert [i.kind for i in archive.list_dir(other.parent / "backups")] == ["pre-migration"]
    assert backups() == []


# --- the alembic command line itself ----------------------------------------------------
# 1.1.0 bug: env.py asked every command for its target revision, so read-only commands
# (`alembic current`, `history -i`, `show current`...) failed with KeyError:
# 'destination_rev'. Now only a real schema change (upgrade/downgrade with a non-empty
# plan) makes a copy, and everything else runs untouched.

FAILING_BACKUP = (
    "import sys\n"
    "from app.services.backups import archive\n"
    "def failing(*args, **kwargs):\n"
    "    raise archive.BackupError('Немає місця на диску')\n"
    "archive.create_backup = failing\n"
    "from alembic.config import main\n"
    "main(argv=sys.argv[1:], prog='alembic')\n")


@pytest.fixture()
def alembic_cli(env):
    """`python -m alembic ...` exactly as run.bat / the user runs it (temp storage)."""
    settings = get_settings()
    settings.ensure_directories()
    environment = dict(os.environ, PYTHONIOENCODING="utf-8")

    def call(*args, failing_backup=False):
        prefix = ["-c", FAILING_BACKUP] if failing_backup else ["-m", "alembic"]
        result = subprocess.run([sys.executable, *prefix, *args], cwd=str(BASE_DIR),
                                env=environment, capture_output=True, text=True,
                                encoding="utf-8", timeout=120)
        out = result.stdout + result.stderr
        assert "Traceback" not in out or failing_backup, out
        return result.returncode, out

    call.url = settings.effective_database_url
    return call


def _previous(head: str) -> str:
    """The revision right below head (stage 11.2+ adds revisions on top of 0008)."""
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(make_alembic_config("sqlite://")) \
        .get_revision(head).down_revision


def at_0007_with_a_lead(url):
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0007")
    add_lead(url, 1, "Кава")


def test_read_only_alembic_commands_work_and_make_no_backup(alembic_cli):
    url = alembic_cli.url
    at_0007_with_a_lead(url)
    head = head_revision()

    code, out = alembic_cli("current")
    assert code == 0, out
    assert "0007" in out and "(head)" not in out and "destination_rev" not in out
    code, out = alembic_cli("history", "-i")
    previous = _previous(head)
    assert code == 0 and "0006 -> 0007 (current)" in out, out
    assert f"{previous} -> {head} (head)" in out, out
    code, out = alembic_cli("heads")
    assert code == 0 and f"{head} (head)" in out, out
    code, out = alembic_cli("show", "current")
    assert code == 0 and "Revision ID: 0007" in out, out
    for args in (("history",), ("current", "-v"), ("branches",)):
        code, out = alembic_cli(*args)
        assert code == 0, (args, out)

    assert backups() == []
    assert revision(url) == "0007" and lead_names(url) == ["Кава"]


def test_cli_upgrade_and_downgrade_back_up_only_a_real_change(alembic_cli):
    url = alembic_cli.url
    at_0007_with_a_lead(url)
    head = head_revision()

    code, out = alembic_cli("upgrade", "head")
    assert code == 0, out
    [item] = backups()
    assert item.kind == "pre-migration" and item.manifest["alembic_revision"] == "0007"
    assert item.manifest["note"] == f"Перед міграцією з 0007 до {head}"
    assert str(item.path) in out and item.manifest["counts"]["leads"] == 1
    assert revision(url) == head

    # Already at head: nothing changes, no new copy; the read-only commands still work.
    code, out = alembic_cli("upgrade", "head")
    assert code == 0 and "Резервна копія" not in out, out
    code, out = alembic_cli("current")
    assert code == 0 and f"{head} (head)" in out, out
    code, out = alembic_cli("check")  # the models match the migrations
    assert code == 0 and "No new upgrade operations detected" in out, out
    assert len(backups()) == 1

    # A relative downgrade is a schema change too: a copy of the newer schema first.
    previous = _previous(head)
    code, out = alembic_cli("downgrade", "-1")
    assert code == 0, out
    newest = backups()[0]  # backups() lists the newest first
    assert [i.manifest["alembic_revision"] for i in backups()] == [head, "0007"]
    assert newest.manifest["note"] == f"Перед міграцією з {head} до {previous}"
    assert str(newest.path) in out
    assert revision(url) == previous and lead_names(url) == ["Кава"]

    code, out = alembic_cli("upgrade", "head")
    assert code == 0 and "Резервна копія бази перед міграцією" in out, out
    assert [i.manifest["alembic_revision"] for i in backups()] == [previous, head, "0007"]
    assert backups()[0].manifest["note"] == f"Перед міграцією з {previous} до {head}"
    assert revision(url) == head and lead_names(url) == ["Кава"]
    tables, _, _ = inspect_db(url)
    assert NEW_TABLES <= tables


def test_cli_stamp_and_offline_sql_make_no_backup(alembic_cli):
    url = alembic_cli.url
    at_0007_with_a_lead(url)
    head = head_revision()

    code, out = alembic_cli("upgrade", f"0007:{head}", "--sql")
    assert code == 0 and "CREATE TABLE lead_scores" in out, out
    assert revision(url) == "0007"  # offline mode only prints SQL
    code, out = alembic_cli("downgrade", f"{head}:0007", "--sql")
    assert code == 0 and "DROP TABLE lead_scores" in out, out
    # stamp only rewrites the version number
    assert alembic_cli("stamp", head)[0] == 0 and revision(url) == head
    assert alembic_cli("stamp", "0007")[0] == 0 and revision(url) == "0007"
    assert backups() == []
    tables, _, _ = inspect_db(url)
    assert not (NEW_TABLES & tables)


def test_cli_migration_does_not_run_when_the_backup_fails(alembic_cli):
    url = alembic_cli.url
    head = head_revision()
    command.upgrade(make_alembic_config(url), "head")  # a new database: no copy needed
    add_lead(url, 1, "Кава")

    code, out = alembic_cli("downgrade", "-1", failing_backup=True)
    assert code != 0
    assert "Міграцію НЕ виконано" in out and "Немає місця на диску" in out
    assert revision(url) == head and lead_names(url) == ["Кава"]
    tables, _, _ = inspect_db(url)
    assert NEW_TABLES <= tables
    code, out = alembic_cli("current")
    assert code == 0 and f"{head} (head)" in out, out
    assert backups() == []


def test_read_only_commands_through_the_python_api(env):
    url = get_settings().effective_database_url
    at_0007_with_a_lead(url)
    cfg = make_alembic_config(url)
    cfg.stdout = io.StringIO()
    command.current(cfg)
    command.current(cfg, verbose=True)
    command.history(cfg, indicate_current=True)
    command.show(cfg, "current")
    out = cfg.stdout.getvalue()
    assert "0007" in out and "(current)" in out
    command.stamp(cfg, head_revision())
    command.stamp(cfg, "0007")
    assert backups() == [] and revision(url) == "0007"


# --- migration 0008 ----------------------------------------------------------------------

def test_0008_is_additive_and_keeps_every_row(env):
    url = get_settings().effective_database_url
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0007")
    add_lead(url, 1, "Кава")
    add_lead(url, 2, "Барбершоп")
    queries = ("SELECT id, name, crm_status, priority, website_status FROM businesses ORDER BY id",
               "SELECT business_id, value_normalized, is_primary FROM contacts",
               "SELECT business_id, kind, text FROM interactions")
    before = run(url, *queries)
    tables_before, columns_before, indexes_before = inspect_db(url)

    command.upgrade(cfg, "0008")  # this test is about 0008 (stage 11.2+ adds 0009+)
    tables, columns, indexes = inspect_db(url)
    assert tables == tables_before | NEW_TABLES and columns == columns_before
    assert indexes == indexes_before and NEW_INDEX in activity_indexes(url)
    assert run(url, *queries) == before
    # Nothing is calculated by the migration: scores are filled by the app.
    assert run(url, "SELECT COUNT(*) FROM lead_scores")[0] == [(0,)]

    run(url, "INSERT INTO tags (id, name, name_normalized, color, created_at, updated_at) "
             f"VALUES (1, 'VIP', 'vip', 'amber', '{NOW}', '{NOW}')",
        f"INSERT INTO business_tags (business_id, tag_id, created_at) VALUES (1, 1, '{NOW}')")
    command.downgrade(cfg, "0007")
    tables, columns, indexes = inspect_db(url)
    assert tables == tables_before and columns == columns_before
    assert indexes == indexes_before and NEW_INDEX not in activity_indexes(url)
    assert run(url, *queries) == before

    command.upgrade(cfg, "head")
    assert run(url, *queries) == before and revision(url) == head_revision()


def test_env_example_lists_only_real_settings_and_the_new_ones():
    from app.core.config import Settings

    keys = set()
    for line in (BASE_DIR / ".env.example").read_text(encoding="utf-8").splitlines():
        line = line.strip().lstrip("# ").strip()
        if "=" in line and line.split("=", 1)[0].isupper():
            keys.add(line.split("=", 1)[0].lower())
    assert keys <= set(Settings.model_fields), keys - set(Settings.model_fields)
    new = {name for name in Settings.model_fields
           if name.startswith("backup_") or name == "scoring_background"}
    assert len(new) == 9 and new <= keys
