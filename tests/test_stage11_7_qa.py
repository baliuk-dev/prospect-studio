"""Stage 11.7 final QA: migration round trip with data of every stage, version 2.0.0."""
import importlib.util
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from app.core.config import Settings, get_settings
from tests.crm_data import add_reminder, create_lead, set_status
from tests.demo_data import create_business, create_demo
from tests.helpers import head_revision

ROOT = Path(__file__).resolve().parents[1]


def qa_module():
    spec = importlib.util.spec_from_file_location("qa_migrations",
                                                  ROOT / "scripts" / "qa_migrations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fill(client) -> int:
    lead = create_lead(client, "Кав'ярня QA", phone="+380671112233")["id"]
    set_status(client, lead, "CONTACTED")
    assert client.post(f"/api/crm/leads/{lead}/interactions",
                       json={"kind": "NOTE", "text": "Нотатка"}).status_code == 201
    add_reminder(client, lead, datetime.now(timezone.utc) + timedelta(days=1))
    assert client.post("/api/crm/tags", json={"name": "QA"}).status_code == 201
    assert client.post("/api/comms/templates", json={
        "name": "QA", "channel": "ANY", "body": "Добрий день, {{name}}!"}).status_code == 201
    sequence = client.post("/api/sequences", json={"name": "QA", "steps": [
        {"delay_days": 0, "channel": "PHONE", "title": "Подзвонити"}]})
    assert sequence.status_code == 201, sequence.text
    assert client.post(f"/api/sequences/{sequence.json()['id']}/enroll",
                       json={"business_ids": [lead]}).status_code == 200
    assert client.post("/api/proposals", json={"business_id": lead}).status_code == 201
    business = create_business(client, "Перукарня QA")
    create_demo(client, business["id"])
    goals = client.get("/api/analytics/goals").json()
    assert client.put("/api/analytics/goals", json={**goals, "leads_target": 7}).status_code == 200
    return lead


def test_round_trip_keeps_data_of_every_stage(client):
    fill(client)
    path = get_settings().sqlite_path
    with closing(sqlite3.connect(path)) as conn:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("businesses", "interactions", "reminders", "tags", "sequences",
                            "proposals", "deals", "demo_sites")}
    assert all(counts.values()), counts
    lines: list[str] = []
    qa = qa_module()
    assert qa.round_trip(path, "0007", log=lines.append), "\n".join(lines)
    assert any("На ревізії 0007" in line and "дані збережено" in line for line in lines)
    assert any(line.startswith("Порожня база") and line.endswith("OK") for line in lines)
    assert lines[-1] == "РЕЗУЛЬТАТ: усе гаразд"
    with closing(sqlite3.connect(path)) as conn:  # the original file is never migrated
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == \
            head_revision()
        assert conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == counts["tags"]


def _is_open(conn: sqlite3.Connection) -> bool:
    try:
        _ = conn.total_changes  # raises on a closed connection
    except sqlite3.ProgrammingError as exc:
        assert "closed" in str(exc), exc
        return False
    return True


def test_round_trip_closes_every_connection_before_cleanup(client, monkeypatch):
    """Windows cannot delete an open SQLite file (PermissionError, WinError 32): before a
    temporary folder of the QA script is removed, every connection to the files in it —
    the script's own sqlite3 ones and alembic's (SQLAlchemy) — must be closed, every
    engine disposed, the copy in rollback-journal mode and no -wal / -shm files left."""
    import sqlalchemy
    from sqlalchemy import event

    fill(client)
    source = get_settings().sqlite_path
    real_connect = sqlite3.connect
    with closing(real_connect(source)) as conn:  # the app keeps its database in WAL mode
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    opened: list[tuple[str, Path, sqlite3.Connection]] = []
    engines: list[sqlalchemy.engine.Engine] = []
    disposed: set[int] = set()
    checked: list[str] = []
    problems: list[str] = []

    def tracking(origin: str):
        def connect(database, *args, **kwargs):
            conn = real_connect(database, *args, **kwargs)
            opened.append((origin, Path(os.fspath(database)).resolve(), conn))
            return conn
        return connect

    real_engine_from_config = sqlalchemy.engine_from_config

    def engine_from_config(*args, **kwargs):
        engine = real_engine_from_config(*args, **kwargs)
        engines.append(engine)
        event.listen(engine, "engine_disposed", lambda target: disposed.add(id(target)))
        return engine

    class CheckedTemporaryDirectory(tempfile.TemporaryDirectory):
        def __exit__(self, *exc):
            try:
                self.inspect(Path(self.name).resolve())
            finally:
                super().__exit__(*exc)

        @staticmethod
        def inspect(folder: Path) -> None:
            def inside(path) -> bool:
                return folder in Path(path).resolve().parents

            problems.extend(f"{folder.name}: {origin} connection to {path.name} is open"
                            for origin, path, conn in opened
                            if inside(path) and _is_open(conn))
            problems.extend(f"{folder.name}: engine for {Path(e.url.database).name} "
                            "is not disposed" for e in engines
                            if inside(e.url.database) and id(e) not in disposed)
            problems.extend(f"{folder.name}: {item.name} left" for item in folder.iterdir()
                            if item.name.endswith(("-wal", "-shm")))
            copy = folder / "copy.db"
            if copy.exists():
                with closing(real_connect(copy)) as conn:
                    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                if mode != "delete":
                    problems.append(f"{folder.name}: copy.db journal_mode={mode}")
            checked.append(folder.name)

    qa = qa_module()
    monkeypatch.setattr(qa, "tempfile",
                        SimpleNamespace(TemporaryDirectory=CheckedTemporaryDirectory))
    monkeypatch.setattr(sqlite3, "connect", tracking("sqlite3"))
    monkeypatch.setattr(sqlite3.dbapi2, "connect", tracking("SQLAlchemy"))  # pysqlite
    monkeypatch.setattr(sqlalchemy, "engine_from_config", engine_from_config)  # env.py
    lines: list[str] = []
    assert qa.round_trip(source, head_revision_before(), log=lines.append), "\n".join(lines)
    assert lines[-1] == "РЕЗУЛЬТАТ: усе гаразд"
    assert not problems, "\n".join(problems)
    assert len(checked) == 2, checked  # the copy of the database and the new empty one
    origins = {origin for origin, path, _ in opened if path.parent.name in checked}
    assert origins == {"sqlite3", "SQLAlchemy"}, origins
    assert engines and all(id(engine) in disposed for engine in engines)
    left = [path.name for origin, path, conn in opened if origin == "sqlite3" and _is_open(conn)]
    assert not left, left  # the script's connections to the original are closed as well


def head_revision_before() -> str:
    """The revision just below head: one step down and back keeps the test quick."""
    order = qa_module().revisions()
    return order[-2]


def test_round_trip_rejects_unknown_revision(migrated_env):
    qa = qa_module()
    try:
        qa.round_trip(get_settings().sqlite_path, "9999", log=lambda _: None)
    except ValueError as exc:
        assert "9999" in str(exc)
    else:
        raise AssertionError("unknown revision accepted")
    assert qa.revisions()[0] == "0001" and qa.revisions()[-1] == head_revision()


def test_version_2_0_0(client):
    # 2.0.1 (stage 12.1) keeps 2.0.0 in the docs; the exact current version is checked in
    # tests/test_stage12_1_workflow.py.
    version = Settings(_env_file=None).app_version
    assert tuple(int(part) for part in version.split(".")) >= (2, 0, 0)
    assert client.get("/api/health").json()["version"] == version
    for name in ("README.md", "CHANGELOG.md", "PROJECT_STATUS.md"):
        assert "2.0.0" in (ROOT / name).read_text(encoding="utf-8"), name
