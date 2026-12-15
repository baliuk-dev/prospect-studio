"""Backups from the command line (also when the app is stopped).

    .\\.venv\\Scripts\\python.exe scripts\\backup.py create [--no-uploads] [--note TEXT]
    .\\.venv\\Scripts\\python.exe scripts\\backup.py list
    .\\.venv\\Scripts\\python.exe scripts\\backup.py check <name or path to .zip>
    .\\.venv\\Scripts\\python.exe scripts\\backup.py restore <name or path to .zip> [--yes]

restore is meant for a stopped app: it refuses while the app answers on its port or holds
the database (unless --force). Before restoring, the current state is saved as a
"pre-restore" backup, so a restore can always be undone the same way.
"""
import argparse
import socket
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.services.backups import archive, service  # noqa: E402
from app.services.backups.archive import BackupError  # noqa: E402


def _size(value: int) -> str:
    size = float(value)
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if size < 1024 or unit == "ГБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} Б"


def _counts(manifest: dict) -> str:
    counts = manifest.get("counts") or {}
    labels = (("leads", "лідів"), ("contacts", "контактів"), ("interactions", "взаємодій"),
              ("demo_sites", "демо-сайтів"))
    parts = [f"{counts[key]} {label}" for key, label in labels if isinstance(counts.get(key), int)]
    return ", ".join(parts) or "—"


def _app_running(settings) -> bool:
    host = settings.host if settings.host not in ("0.0.0.0", "::", "") else "127.0.0.1"
    try:
        with socket.create_connection((host, settings.port), timeout=0.5):
            return True
    except OSError:
        return False


def _db_locked(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        conn = sqlite3.connect(str(path), timeout=1)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.rollback()
        finally:
            conn.close()
        return False
    except sqlite3.OperationalError:
        return True


def _resolve(settings, value: str):
    """A backup name in storage/backups or a path to a .zip file elsewhere."""
    if archive.parse_name(value) is not None and (settings.backups_dir / value).is_file():
        return service.get(settings, value), False
    path = Path(value)
    if not path.is_file():
        raise SystemExit(f"Резервну копію не знайдено: {value}")
    if path.resolve().parent == settings.backups_dir.resolve() \
            and archive.parse_name(path.name) is not None:
        return service.get(settings, path.name), False
    with path.open("rb") as stream:
        info = service.save_upload(settings, stream)
    print(f"Файл перевірено і скопійовано в {info.path}")
    return info, True


def cmd_create(settings, args) -> int:
    info = service.create(settings, "manual", include_uploads=not args.no_uploads,
                          note=args.note or "")
    print(f"Створено: {info.path}")
    print(f"Розмір: {_size(info.size)}; у копії: {_counts(info.manifest)}")
    return 0


def cmd_list(settings, args) -> int:
    items = service.list_backups(settings)
    if not items:
        print(f"Резервних копій немає ({settings.backups_dir})")
        return 0
    print(f"Резервні копії в {settings.backups_dir}:")
    for item in items:
        stamp = item.created_at.astimezone().strftime("%d.%m.%Y %H:%M") if item.created_at else "—"
        print(f"  {item.name}  {stamp}  {_size(item.size):>9}  {item.kind_label}  "
              f"[{_counts(item.manifest)}]")
    return 0


def cmd_check(settings, args) -> int:
    path = Path(args.backup)
    if not path.is_file():
        path = settings.backups_dir / args.backup
    if not path.is_file():
        print(f"Резервну копію не знайдено: {args.backup}")
        return 2
    known, head = service.revisions()
    try:
        manifest = archive.check_archive(path, known_revisions=known, head=head,
                                         work_dir=settings.backups_dir)
    except BackupError as exc:
        print(f"Копія пошкоджена або не підходить: {exc}")
        return 1
    print(f"Копія в порядку: {path.name}")
    print(f"Версія застосунку: {manifest.get('app_version') or '—'}; "
          f"ревізія бази: {manifest.get('alembic_revision') or '—'}")
    print(f"У копії: {_counts(manifest)}")
    if manifest.get("needs_upgrade"):
        print("Копія зі старішої версії: під час відновлення базу буде оновлено автоматично.")
    return 0


def _fresh_restore(settings, info, manifest) -> None:
    """No database yet (new installation): the archive simply becomes the database."""
    path = service.db_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    archive.extract_db(info.path, path)
    if manifest.get("needs_upgrade"):
        service.upgrade_database(settings.effective_database_url)
    if (manifest.get("uploads") or {}).get("included"):
        archive.extract_uploads(info.path, settings.uploads_dir)


def cmd_restore(settings, args) -> int:
    path = service.db_path(settings)
    if not args.force:
        if _app_running(settings):
            print(f"Застосунок зараз працює (порт {settings.port}). Закрий вікно run.bat і "
                  "повтори команду, або віднови копію в застосунку: Налаштування → "
                  "Резервні копії.")
            return 3
        if _db_locked(path):
            print("База зараз використовується іншою програмою. Закрий застосунок і повтори.")
            return 3
    info, _uploaded = _resolve(settings, args.backup)
    manifest = service.check(settings, info.name)
    print(f"Буде відновлено: {info.name} ({info.kind_label})")
    print(f"У копії: {_counts(manifest)}")
    if not args.yes:
        print(f"Поточні дані буде замінено (перед цим їх збережено в окрему копію). "
              f"Щоб продовжити, введи {service.CONFIRM_WORD}:")
        answer = input("> ").strip()
        if answer.upper() not in (service.CONFIRM_WORD, "RESTORE"):
            print("Скасовано, нічого не змінено.")
            return 1
    if not path.exists():
        _fresh_restore(settings, info, manifest)
        print(f"Готово: базу створено з копії {info.name}")
        return 0
    from app.database.session import dispose_engine

    try:
        result = service.restore(settings, info.name, stop_services=lambda: None,
                                 start_services=lambda: None, busy_jobs=lambda: 0)
    finally:
        dispose_engine()
    print(f"Готово: відновлено {result.restored.name}")
    print(f"Попередній стан збережено: {result.pre_restore.name}")
    if result.upgraded:
        print(f"Базу оновлено з ревізії {result.from_revision} до поточної версії.")
    if result.uploads_restored:
        print("Завантажені файли (фото демо-сайтів) теж відновлено.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Резервні копії PROSPECT STUDIO")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="Створити резервну копію зараз")
    create.add_argument("--no-uploads", action="store_true", help="Без завантажених файлів")
    create.add_argument("--note", default="", help="Примітка до копії")
    sub.add_parser("list", help="Показати резервні копії")
    check = sub.add_parser("check", help="Перевірити копію")
    check.add_argument("backup", help="Назва копії або шлях до .zip")
    restore = sub.add_parser("restore", help="Відновити копію (застосунок має бути закритий)")
    restore.add_argument("backup", help="Назва копії або шлях до .zip")
    restore.add_argument("--yes", action="store_true", help="Без запитання підтвердження")
    restore.add_argument("--force", action="store_true",
                         help="Не перевіряти, чи працює застосунок")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    settings = get_settings()
    settings.ensure_directories()
    handlers = {"create": cmd_create, "list": cmd_list, "check": cmd_check,
                "restore": cmd_restore}
    try:
        return handlers[args.command](settings, args)
    except (AppError, BackupError) as exc:
        print(f"Помилка: {getattr(exc, 'message', None) or exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
