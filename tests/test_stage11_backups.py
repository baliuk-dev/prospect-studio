"""Stage 11.1: backups — create, list, download, delete, upload, check, restore (with an
automatic pre-restore copy and a rollback when something fails), maintenance mode and the
daily schedule. A backup never changes the data; a restore can always be undone."""
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from alembic import command

from app.core.config import get_settings
from app.services.backups import archive, service
from app.services.backups.archive import BackupError
from app.services.backups.maintenance import state as maintenance
from app.services.backups.service import BackupScheduler
from tests.crm_data import create_lead, error_code
from tests.helpers import head_revision, make_alembic_config


def names(client) -> list[str]:
    items = client.get("/api/crm/leads", params={"limit": 200}).json()["items"]
    return sorted(item["name"] for item in items)


def backup(client, **body) -> dict:
    response = client.post("/api/backups", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def restore(client, name, confirm="ВІДНОВИТИ"):
    return client.post(f"/api/backups/{name}/restore", json={"confirm": confirm})


def write_zip(path: Path, entries: dict) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        for name, data in entries.items():
            handle.writestr(name, data)
    return path


def small_db(path: Path, revision="0008", rows=3) -> Path:
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
    if revision is not None:
        conn.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
    conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT)")
    conn.executemany("INSERT INTO notes (text) VALUES (?)", [(f"n{i}",) for i in range(rows)])
    conn.commit()
    conn.close()
    return path


def manifest_for(db: Path, **extra) -> str:
    data = {"format": archive.FORMAT, "db_sha256": archive.sha256_file(db),
            "uploads": {"included": False}}
    data.update(extra)
    return json.dumps(data)


# --- the API: create, list, download, check, delete -------------------------------------

def test_create_list_download_check_and_delete(client):
    create_lead(client, "Кава", phone="067 123 45 67")
    settings = get_settings()
    uploads = settings.uploads_dir / "demo" / "1"
    uploads.mkdir(parents=True)
    (uploads / "photo.jpg").write_bytes(b"\xff\xd8jpeg")
    (settings.uploads_dir / "geo").mkdir(parents=True, exist_ok=True)
    (settings.uploads_dir / "geo" / "import.geojson").write_text("{}")

    item = backup(client, note="Перед експериментом")
    assert item["kind"] == "manual" and item["kind_label"] == "Вручну"
    assert item["name"].startswith("prospect-") and item["name"].endswith("-manual.zip")
    assert item["counts"]["leads"] == 1 and item["alembic_revision"] == head_revision()
    assert item["app_version"] == settings.app_version and item["note"] == "Перед експериментом"
    assert item["uploads_included"] is True and item["uploads_files"] == 1

    with zipfile.ZipFile(settings.backups_dir / item["name"]) as handle:
        entries = set(handle.namelist())
        manifest = json.loads(handle.read("manifest.json"))
    assert entries == {"prospect.db", "manifest.json", "uploads/demo/1/photo.jpg"}
    assert manifest["kind"] == "manual" and manifest["counts"]["leads"] == 1

    listed = client.get("/api/backups").json()
    assert [i["name"] for i in listed["items"]] == [item["name"]]
    assert listed["auto"] is False and listed["before_migration"] is True
    assert listed["current_revision"] == listed["head_revision"] == head_revision()
    assert listed["total_size"] == item["size"] and listed["keep"]["daily"] == 14

    download = client.get(f"/api/backups/{item['name']}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    assert download.content == (settings.backups_dir / item["name"]).read_bytes()

    checked = client.get(f"/api/backups/{item['name']}/check").json()
    assert checked["ok"] is True and checked["needs_upgrade"] is False
    assert checked["counts"]["leads"] == 1 and checked["uploads_included"] is True

    without = backup(client, include_uploads=False)
    assert without["uploads_included"] is False and without["uploads_files"] == 0

    assert client.delete(f"/api/backups/{item['name']}").status_code == 204
    assert [i["name"] for i in client.get("/api/backups").json()["items"]] == [without["name"]]
    # The data itself is untouched by backups.
    assert names(client) == ["Кава"]


def test_unknown_or_unsafe_names_are_not_found(client):
    for name in ("nope.zip", "..%2Fprospect.db", "prospect-20240101-000000-manual.zip",
                 "prospect-20240101-000000-evil.zip"):
        assert client.get(f"/api/backups/{name}/download").status_code == 404, name
        assert client.get(f"/api/backups/{name}/check").status_code == 404, name
        assert client.delete(f"/api/backups/{name}").status_code == 404, name
    # A file in the folder that does not look like a backup is never listed or served.
    settings = get_settings()
    (settings.backups_dir / "notes.zip").write_bytes(b"x")
    assert client.get("/api/backups").json()["items"] == []
    assert client.get("/api/backups/notes.zip/download").status_code == 404


# --- archives ----------------------------------------------------------------------------

def test_the_snapshot_includes_data_still_in_the_wal(tmp_path):
    db = small_db(tmp_path / "live.db", rows=0)
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.executemany("INSERT INTO notes (text) VALUES (?)", [(f"w{i}",) for i in range(50)])
    conn.commit()
    try:
        assert Path(str(db) + "-wal").stat().st_size > 0
        info = archive.create_backup(db, tmp_path / "backups", "manual", app_version="1.1.0")
    finally:
        conn.close()
    extracted = tmp_path / "out.db"
    archive.extract_db(info.path, extracted)
    copy = sqlite3.connect(str(extracted))
    try:
        assert copy.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 50
        assert copy.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        copy.close()
    assert info.manifest["alembic_revision"] == "0008"
    assert info.manifest["db_sha256"] == archive.sha256_file(extracted)
    assert not [p for p in (tmp_path / "backups").iterdir() if p.name.startswith(".")]


def test_names_never_collide_and_retention_keeps_manual_copies(tmp_path):
    directory = tmp_path / "backups"
    directory.mkdir()
    for stamp in ("20240101-000000", "20240102-000000", "20240103-000000", "20240104-000000"):
        (directory / f"prospect-{stamp}-daily.zip").write_bytes(b"x")
        (directory / f"prospect-{stamp}-manual.zip").write_bytes(b"x")
    (directory / "prospect-20240105-000000-pre-migration.zip").write_bytes(b"x")
    removed = archive.apply_retention(directory, {"daily": 2, "pre-migration": 1})
    assert sorted(removed) == ["prospect-20240101-000000-daily.zip",
                               "prospect-20240102-000000-daily.zip"]
    kinds = [item.kind for item in archive.list_dir(directory)]
    assert kinds.count("manual") == 4 and kinds.count("daily") == 2
    assert kinds.count("pre-migration") == 1

    from datetime import datetime, timezone

    moment = datetime(2024, 1, 4, tzinfo=timezone.utc)
    assert archive.new_name(directory, "daily", moment) == "prospect-20240104-000000-2-daily.zip"
    assert archive.parse_name("prospect-20240104-000000-2-daily.zip")[1] == "daily"
    assert archive.parse_name("prospect-20241399-000000-daily.zip") is None
    with pytest.raises(ValueError):
        archive.new_name(directory, "evil")


def test_the_retention_of_the_app_applies_after_each_new_copy(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "backup_keep_daily", 2)
    for _ in range(3):
        service.create(settings, "daily")
    service.create(settings, "manual")
    kinds = sorted(item.kind for item in service.list_backups(settings))
    assert kinds == ["daily", "daily", "manual"]


@pytest.mark.parametrize("case, message", [
    ("not_zip", "не є ZIP"),
    ("no_manifest", "немає prospect.db або manifest.json"),
    ("no_db", "немає prospect.db або manifest.json"),
    ("traversal", "Недопустимий шлях"),
    ("absolute", "Недопустимий шлях"),
    ("backslash", "Недопустимий шлях"),
    ("stray_file", "Недопустимий шлях"),
    ("bad_manifest", "Пошкоджений manifest.json"),
    ("other_format", "Невідомий формат"),
    ("checksum", "Контрольна сума"),
    ("not_sqlite", "пошкоджена"),
    ("no_revision", "не має версії міграцій"),
    ("newer_revision", "невідому версію міграцій"),
])
def test_check_archive_rejects_bad_files(tmp_path, case, message):
    db = small_db(tmp_path / "db.db")
    good = db.read_bytes()
    entries = {"prospect.db": good, "manifest.json": manifest_for(db)}
    if case == "not_zip":
        path = tmp_path / "x.zip"
        path.write_bytes(b"definitely not a zip")
    else:
        if case == "no_manifest":
            del entries["manifest.json"]
        elif case == "no_db":
            del entries["prospect.db"]
        elif case == "traversal":
            entries["uploads/../../evil.txt"] = "x"
        elif case == "absolute":
            entries["/etc/evil"] = "x"
        elif case == "backslash":
            entries["uploads\\..\\evil"] = "x"
        elif case == "stray_file":
            entries["run.bat"] = "x"
        elif case == "bad_manifest":
            entries["manifest.json"] = "{not json"
        elif case == "other_format":
            entries["manifest.json"] = json.dumps({"format": 99})
        elif case == "checksum":
            entries["manifest.json"] = manifest_for(db, db_sha256="0" * 64)
        elif case == "not_sqlite":
            entries["prospect.db"] = b"garbage" * 1000
            entries["manifest.json"] = json.dumps({"format": archive.FORMAT})
        elif case == "no_revision":
            other = small_db(tmp_path / "norev.db", revision=None)
            entries = {"prospect.db": other.read_bytes(), "manifest.json": manifest_for(other)}
        elif case == "newer_revision":
            other = small_db(tmp_path / "new.db", revision="0099")
            entries = {"prospect.db": other.read_bytes(), "manifest.json": manifest_for(other)}
        path = write_zip(tmp_path / "x.zip", entries)
    with pytest.raises(BackupError) as caught:
        archive.check_archive(path, known_revisions={"0007", "0008"}, head="0008",
                              work_dir=tmp_path)
    assert message in str(caught.value)
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".check-")]


def test_check_archive_accepts_a_good_file_and_flags_older_revisions(tmp_path):
    db = small_db(tmp_path / "db.db", revision="0007")
    path = write_zip(tmp_path / "ok.zip", {"prospect.db": db.read_bytes(),
                                          "manifest.json": manifest_for(db),
                                          "uploads/demo/a.jpg": b"jpg"})
    result = archive.check_archive(path, known_revisions={"0007", "0008"}, head="0008")
    assert result["integrity"] == "ok" and result["alembic_revision"] == "0007"
    assert result["needs_upgrade"] is True


def test_check_archive_rejects_a_zip_bomb(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "MAX_RATIO", 10)
    db = small_db(tmp_path / "db.db")
    path = write_zip(tmp_path / "bomb.zip", {"prospect.db": db.read_bytes(),
                                            "manifest.json": manifest_for(db),
                                            "uploads/zeros.bin": b"\0" * 200000})
    with pytest.raises(BackupError, match="Підозрілий розмір"):
        archive.check_archive(path)


@pytest.mark.parametrize("name, ok", [
    ("prospect.db", True), ("manifest.json", True), ("uploads/demo/1/a.jpg", True),
    ("uploads", False), ("uploads/../prospect.db", False), ("../prospect.db", False),
    ("/uploads/a", False), ("C:/uploads/a", False), ("uploads\\a.jpg", False),
    ("other/a.jpg", False), ("run.bat", False), ("", False), ("uploads/a\x00b", False),
])
def test_safe_entry(name, ok):
    assert archive.safe_entry(name) is ok


def test_extract_uploads_never_writes_outside_the_target(tmp_path):
    path = write_zip(tmp_path / "evil.zip", {"uploads/ok.txt": "ok",
                                            "uploads/../../escaped.txt": "evil"})
    target = tmp_path / "deep" / "uploads"
    with pytest.raises(BackupError, match="Недопустимий шлях"):
        archive.extract_uploads(path, target)
    assert not (tmp_path / "escaped.txt").exists()
    assert not (tmp_path / "deep" / "escaped.txt").exists()
    good = write_zip(tmp_path / "good.zip", {"uploads/demo/1/a.jpg": "a", "prospect.db": "x"})
    assert archive.extract_uploads(good, tmp_path / "out") == 1
    assert (tmp_path / "out" / "demo" / "1" / "a.jpg").read_text() == "a"


# --- upload ------------------------------------------------------------------------------

def test_upload_checks_the_file_and_lists_it(client, tmp_path):
    create_lead(client, "Кава")
    made = service.create(get_settings(), "manual")
    data = made.path.read_bytes()
    response = client.post("/api/backups/upload",
                           files={"file": ("моя копія.zip", data, "application/zip")})
    assert response.status_code == 201, response.text
    uploaded = response.json()
    assert uploaded["kind"] == "uploaded" and uploaded["counts"]["leads"] == 1
    assert uploaded["name"].endswith("-uploaded.zip")

    wrong_type = client.post("/api/backups/upload",
                             files={"file": ("copy.txt", data, "text/plain")})
    assert wrong_type.status_code == 422
    garbage = client.post("/api/backups/upload",
                          files={"file": ("copy.zip", b"not a zip", "application/zip")})
    assert garbage.status_code == 400 and error_code(garbage) == "backup_error"
    assert "ZIP" in garbage.json()["error"]["message"]
    kinds = sorted(item["kind"] for item in client.get("/api/backups").json()["items"])
    assert kinds == ["manual", "uploaded"]
    leftovers = [p.name for p in get_settings().backups_dir.iterdir() if p.name.startswith(".")]
    assert leftovers == []


def test_upload_size_limit(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "backup_max_upload_mb", 0)
    response = client.post("/api/backups/upload",
                           files={"file": ("copy.zip", b"x" * 10, "application/zip")})
    assert response.status_code == 400 and "більший" in response.json()["error"]["message"]
    assert [p for p in settings.backups_dir.iterdir()] == []


# --- restore -----------------------------------------------------------------------------

def test_restore_returns_the_saved_state_and_can_be_undone(client):
    create_lead(client, "Кава", phone="067 123 45 67")
    saved = backup(client)
    create_lead(client, "Барбершоп")
    assert names(client) == ["Барбершоп", "Кава"]

    wrong = restore(client, saved["name"], confirm="так")
    assert wrong.status_code == 422 and names(client) == ["Барбершоп", "Кава"]

    response = restore(client, saved["name"], confirm=" відновити ")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["restored"]["name"] == saved["name"] and result["upgraded"] is False
    assert result["pre_restore"]["kind"] == "pre-restore"
    assert result["pre_restore"]["counts"]["leads"] == 2
    assert names(client) == ["Кава"]
    assert maintenance.active is False
    # The app keeps working on the restored database (writes, scores).
    lead = create_lead(client, "Квіти", phone="067 123 45 61")
    assert client.get(f"/api/scoring/leads/{lead['id']}").status_code == 200

    undo = restore(client, result["pre_restore"]["name"])
    assert undo.status_code == 200, undo.text
    assert names(client) == ["Барбершоп", "Кава"]
    kinds = sorted(item["kind"] for item in client.get("/api/backups").json()["items"])
    assert kinds == ["manual", "pre-restore", "pre-restore"]


def test_restore_swaps_uploads_and_keeps_temporary_geo_files(client):
    settings = get_settings()
    demo = settings.uploads_dir / "demo" / "1"
    demo.mkdir(parents=True)
    (demo / "old.jpg").write_bytes(b"old")
    saved = backup(client)
    (demo / "old.jpg").unlink()
    (demo / "new.jpg").write_bytes(b"new")
    geo = settings.uploads_dir / "geo"
    geo.mkdir(parents=True, exist_ok=True)
    (geo / "import.geojson").write_text("{}")

    result = restore(client, saved["name"]).json()
    assert result["uploads_restored"] is True
    assert (demo / "old.jpg").read_bytes() == b"old" and not (demo / "new.jpg").exists()
    assert (geo / "import.geojson").read_text() == "{}"
    leftovers = [p.name for p in settings.storage_dir.iterdir() if p.name.startswith(".")]
    assert leftovers == []
    # The pre-restore copy has the newer files.
    with zipfile.ZipFile(settings.backups_dir / result["pre_restore"]["name"]) as handle:
        assert "uploads/demo/1/new.jpg" in handle.namelist()


def test_a_restore_of_an_older_database_upgrades_it(env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "0007")
    with TestClient(create_app()) as client:
        old = create_lead(client, "Кава", phone="067 123 45 67")
        saved = backup(client)
        assert saved["alembic_revision"] == "0007"
    command.upgrade(make_alembic_config(settings.effective_database_url), "head")
    with TestClient(create_app()) as client:
        create_lead(client, "Барбершоп")
        checked = client.get(f"/api/backups/{saved['name']}/check").json()
        assert checked["needs_upgrade"] is True and checked["alembic_revision"] == "0007"
        response = restore(client, saved["name"])
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["upgraded"] is True and result["from_revision"] == "0007"
        assert names(client) == ["Кава"]
        listed = client.get("/api/backups").json()
        assert listed["current_revision"] == head_revision()
        score = client.get(f"/api/scoring/leads/{old['id']}")
        assert score.status_code == 200, score.text
        assert isinstance(score.json()["score"], int)
        assert client.get("/api/crm/tags").status_code == 200
        page = client.get("/leads")
        assert 'data-stage11="on"' in page.text


def test_a_failed_restore_returns_the_previous_state(client, monkeypatch):
    settings = get_settings()
    (settings.uploads_dir / "demo").mkdir(parents=True)
    (settings.uploads_dir / "demo" / "a.jpg").write_bytes(b"a")
    create_lead(client, "Кава")
    saved = backup(client)
    create_lead(client, "Барбершоп")

    def broken(*args, **kwargs):
        raise OSError("диск недоступний")

    monkeypatch.setattr(service, "_swap_uploads", broken)
    response = restore(client, saved["name"])
    assert response.status_code == 400 and error_code(response) == "backup_error"
    message = response.json()["error"]["message"]
    assert "Попередній стан повернуто" in message and "pre-restore" in message
    assert names(client) == ["Барбершоп", "Кава"]
    assert maintenance.active is False
    assert create_lead(client, "Квіти")["name"] == "Квіти"


def test_restore_is_refused_while_a_search_runs(client):
    from app.database.session import get_session_factory
    from app.models import Job
    from app.models.job import JobStatus, JobType

    create_lead(client, "Кава")
    saved = backup(client)
    create_lead(client, "Барбершоп")
    with get_session_factory()() as session:
        session.add(Job(type=JobType.DISCOVERY, status=JobStatus.RUNNING, title="Пошук"))
        session.commit()
    response = restore(client, saved["name"])
    assert response.status_code == 409 and error_code(response) == "jobs_running"
    assert names(client) == ["Барбершоп", "Кава"]
    assert [i["kind"] for i in client.get("/api/backups").json()["items"]] == ["manual"]


def test_restore_of_a_damaged_copy_changes_nothing(client):
    create_lead(client, "Кава")
    saved = backup(client)
    path = get_settings().backups_dir / saved["name"]
    data = bytearray(path.read_bytes())
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as handle:
        manifest = handle.read("manifest.json")
        db = handle.read("prospect.db")
    broken = bytearray(db)
    broken[len(broken) // 2] ^= 0xFF
    write_zip(path, {"prospect.db": bytes(broken), "manifest.json": manifest})
    response = restore(client, saved["name"])
    assert response.status_code == 400 and "Контрольна сума" in response.json()["error"]["message"]
    check = client.get(f"/api/backups/{saved['name']}/check")
    assert check.status_code == 400
    assert names(client) == ["Кава"]
    assert [i["kind"] for i in client.get("/api/backups").json()["items"]] == ["manual"]


# --- maintenance mode --------------------------------------------------------------------

def test_maintenance_mode_answers_503_except_health_status_and_static(client):
    maintenance.begin("restore")
    try:
        api = client.get("/api/crm/leads")
        assert api.status_code == 503 and error_code(api) == "maintenance"
        page = client.get("/leads")
        assert page.status_code == 503 and "Відновлення" in page.text
        assert client.get("/api/health").status_code == 200
        status = client.get("/api/backups/status").json()
        assert status == {"maintenance": True, "reason": "restore"}
        assert client.get("/static/css/app.css").status_code == 200
    finally:
        maintenance.end()
    assert client.get("/api/crm/leads").status_code == 200
    assert client.get("/api/backups/status").json()["maintenance"] is False


def test_wait_idle_counts_running_requests():
    from app.services.backups.maintenance import Maintenance

    state = Maintenance()
    state.enter()
    state.enter()
    assert state.wait_idle(own=1, timeout=0.05) is False
    state.leave()
    assert state.wait_idle(own=1, timeout=0.05) is True


# --- the daily schedule ------------------------------------------------------------------

def test_the_scheduler_makes_one_daily_copy_per_interval(client, monkeypatch):
    settings = get_settings()
    scheduler = BackupScheduler(settings)
    assert scheduler.due() is True
    first = scheduler.run_once()
    assert first is not None and first.kind == "daily"
    assert scheduler.due() is False and scheduler.run_once() is None
    # A manual copy does not count as the daily one.
    first.path.unlink()
    service.create(settings, "manual")
    assert scheduler.due() is True
    # An old daily copy is due again.
    (settings.backups_dir / "prospect-20200101-000000-daily.zip").write_bytes(b"x")
    assert scheduler.due() is True


def test_the_scheduler_waits_during_maintenance_and_survives_errors(client, monkeypatch):
    settings = get_settings()
    scheduler = BackupScheduler(settings)
    maintenance.begin("restore")
    try:
        assert scheduler.run_once() is None
    finally:
        maintenance.end()
    assert service.list_backups(settings) == []

    def failing(*args, **kwargs):
        raise RuntimeError("немає місця")

    monkeypatch.setattr(service, "create", failing)
    assert scheduler.run_once() is None and scheduler.last_error == "немає місця"
    monkeypatch.undo()
    assert scheduler.run_once() is not None and scheduler.last_error is None


def test_the_scheduler_thread_starts_and_stops(client):
    scheduler = BackupScheduler(get_settings(), first_delay=0.01, check_every=60)
    scheduler.start()
    try:
        import time

        deadline = time.monotonic() + 10
        while not service.list_backups(get_settings()) and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        scheduler.stop()
    assert [item.kind for item in service.list_backups(get_settings())] == ["daily"]
    assert scheduler._thread is None


def test_no_database_file_no_scheduled_copy(env):
    settings = get_settings()
    assert settings.sqlite_path is not None and not settings.sqlite_path.exists()
    assert BackupScheduler(settings).run_once() is None
