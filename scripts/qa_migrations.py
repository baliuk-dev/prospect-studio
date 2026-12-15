"""Migration round trip on a COPY of a database (QA, stage 11.7). Developer tool.

    .\\.venv\\Scripts\\python.exe scripts\\qa_migrations.py storage\\app.db
    .\\.venv\\Scripts\\python.exe scripts\\qa_migrations.py storage\\app.db --down-to 0007

The database file is copied into a temporary folder and only the copy is migrated; the
original is just read (stop the app first so the copy is consistent). On the copy:

1. upgrade to the newest revision and take a fingerprint of every table (row count and
   a checksum of all values);
2. downgrade one revision at a time down to ``--down-to`` (default 0007, PROSPECT STUDIO
   1.0.0; ``base`` = empty) with ``PRAGMA integrity_check`` / ``foreign_key_check``
   after every step;
3. compare the tables that exist at that revision with the fingerprint (only their
   columns of that revision);
4. upgrade one revision at a time back to the newest, check again and compare once more;
5. ``alembic check``: the schema matches the models.

Separately a new empty database goes base → head → base → head. Data of tables and
columns added after ``--down-to`` is dropped on the way down — that is what a downgrade
does — so do this only on copies (the script never touches the original file).
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def alembic_config(path: Path):
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    cfg.attributes["skip_backup"] = True  # a temporary copy: nothing to protect
    return cfg


def revisions() -> list[str]:
    """Revision ids from the first to the newest."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(alembic_config(Path("unused.db")))
    return [rev.revision for rev in reversed(list(script.walk_revisions()))]


@contextmanager
def _connect(path: Path) -> Iterator[sqlite3.Connection]:
    """A SQLite connection that is always closed when the block ends.

    ``with sqlite3.connect(...) as conn`` only commits or rolls back — the connection
    stays open until garbage collection. On Windows an open connection keeps the file
    locked, so removing the temporary folder failed with PermissionError (WinError 32).
    """
    conn = sqlite3.connect(path)
    try:
        yield conn
    finally:
        conn.close()


def current(path: Path) -> str:
    with _connect(path) as conn:
        try:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.OperationalError:
            return "base"
    return row[0] if row else "base"


def columns(path: Path) -> dict[str, list[str]]:
    with _connect(path) as conn:
        names = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "AND name != 'alembic_version' ORDER BY name")]
        return {name: [row[1] for row in conn.execute(f'PRAGMA table_info("{name}")')]
                for name in names}


def fingerprint(path: Path, layout: dict[str, list[str]]) -> dict[str, tuple[int, str]]:
    """Table → (rows, sha256 of the sorted rows) over the given columns only."""
    result = {}
    with _connect(path) as conn:
        for table, cols in layout.items():
            select = ", ".join(f'"{col}"' for col in cols)
            rows = sorted(repr(row) for row in conn.execute(f'SELECT {select} FROM "{table}"'))
            digest = hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()
            result[table] = (len(rows), digest)
    return result


def integrity(path: Path) -> list[str]:
    with _connect(path) as conn:
        problems = [row[0] for row in conn.execute("PRAGMA integrity_check") if row[0] != "ok"]
        problems += [f"foreign key: {row}" for row in conn.execute("PRAGMA foreign_key_check")]
    return problems


def _diff(expected: dict, actual: dict) -> list[str]:
    out = []
    for table, (rows, digest) in expected.items():
        got = actual.get(table)
        if got is None:
            out.append(f"{table}: таблиці немає")
        elif got[1] != digest:
            out.append(f"{table}: {rows} → {got[0]} рядків, дані відрізняються")
    return out


def round_trip(source: Path, down_to: str = "0007",
               log: Callable[[str], None] = print) -> bool:
    """Run the whole check on a temporary copy of ``source``; True when all passed."""
    from alembic import command

    order = revisions()
    if down_to != "base" and down_to not in order:
        raise ValueError(f"Немає ревізії {down_to}; є: base, {', '.join(order)}")
    ok = True
    with tempfile.TemporaryDirectory(prefix="ps-qa-mig-") as temp:
        path, reference = Path(temp) / "copy.db", Path(temp) / "head.db"
        with _connect(source) as src, _connect(path) as dst:
            src.backup(dst)  # a consistent copy even while the source uses WAL
            # the copy inherits WAL from the source; a rollback journal leaves no -wal/-shm
            # files behind that could keep the temporary folder busy
            dst.execute("PRAGMA journal_mode=DELETE").fetchone()
        cfg = alembic_config(path)
        log(f"Копія: {path} (ревізія {current(path)})")
        started = time.perf_counter()
        command.upgrade(cfg, "head")
        head = current(path)
        problems = integrity(path)
        ok &= not problems
        shutil.copyfile(path, reference)  # the state to compare with
        layout = columns(path)
        total = sum(rows for rows, _ in fingerprint(path, layout).values())
        log(f"upgrade → {head}: {len(layout)} таблиць, {total} рядків, "
            f"{'OK' if not problems else '; '.join(problems)} "
            f"({time.perf_counter() - started:.1f} с)")
        stop = -1 if down_to == "base" else order.index(down_to)
        for index in range(order.index(head), stop, -1):
            target = order[index - 1] if index > 0 else "base"
            started = time.perf_counter()
            command.downgrade(cfg, target)
            problems = integrity(path)
            ok &= not problems and current(path) == target
            log(f"  downgrade {order[index]} → {target}: "
                f"{'OK' if not problems else '; '.join(problems)} "
                f"({time.perf_counter() - started:.1f} с)")
        low = columns(path)
        expected = fingerprint(reference, low)
        diff = _diff(expected, fingerprint(path, low))
        ok &= not diff
        kept = sum(rows for rows, _ in expected.values())
        log(f"На ревізії {down_to}: {len(low)} таблиць, {kept} рядків — "
            f"{'дані збережено' if not diff else '; '.join(diff)}")
        for index in range(stop + 1, order.index(head) + 1):
            started = time.perf_counter()
            command.upgrade(cfg, order[index])
            problems = integrity(path)
            ok &= not problems
            log(f"  upgrade → {order[index]}: {'OK' if not problems else '; '.join(problems)} "
                f"({time.perf_counter() - started:.1f} с)")
        diff = _diff(expected, fingerprint(path, low))
        same_layout = columns(path) == layout
        ok &= not diff and same_layout and current(path) == head
        log(f"Знову {current(path)}: {'дані збережено' if not diff else '; '.join(diff)}; "
            f"структура {'як до перевірки' if same_layout else 'ВІДРІЗНЯЄТЬСЯ'}")
        ok &= _check(cfg, log)
    ok &= empty_round_trip(log)
    log("РЕЗУЛЬТАТ: " + ("усе гаразд" if ok else "є проблеми (див. вище)"))
    return ok


def _check(cfg, log) -> bool:
    from alembic import command
    from alembic.util import AutogenerateDiffsDetected

    try:
        command.check(cfg)
    except AutogenerateDiffsDetected as exc:
        log(f"alembic check: є розбіжності зі схемою моделей: {exc}")
        return False
    log("alembic check: схема відповідає моделям")
    return True


def empty_round_trip(log: Callable[[str], None] = print) -> bool:
    """A new empty database: base → head → base → head."""
    from alembic import command

    with tempfile.TemporaryDirectory(prefix="ps-qa-mig-") as temp:
        path = Path(temp) / "empty.db"
        cfg = alembic_config(path)
        command.upgrade(cfg, "head")
        head, layout = current(path), columns(path)
        command.downgrade(cfg, "base")
        left = columns(path)
        command.upgrade(cfg, "head")
        ok = not left and columns(path) == layout and current(path) == head \
            and not integrity(path)
        log(f"Порожня база: base → {head} ({len(layout)} таблиць) → base "
            f"({len(left)} таблиць) → {current(path)}: {'OK' if ok else 'ПОМИЛКА'}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path, help="SQLite file (only read; a copy is migrated)")
    parser.add_argument("--down-to", default="0007",
                        help="the lowest revision of the round trip (default 0007; base)")
    args = parser.parse_args()
    if not args.path.is_file():
        print(f"Немає файла {args.path}", file=sys.stderr)
        return 2
    try:
        return 0 if round_trip(args.path.resolve(), args.down_to) else 1
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
