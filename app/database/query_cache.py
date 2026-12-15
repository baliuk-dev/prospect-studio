"""Reuse of heavy read results while the data is unchanged (stage 12.3).

Used for the lead list counters (status counts and the total): turning a page or changing
the sort order with the same filters does not count the whole base again.

A value is reused only while the database is exactly as it was when the value was read:

- every write statement of this process (INSERT / UPDATE / DELETE / anything that is not a
  SELECT) bumps the generation of its table, or of every table when the target is unknown
  (DDL, PRAGMA, a statement this parser does not recognise);
- when a connection that wrote goes back to the pool (after its commit or rollback has
  finished) those generations are bumped again, so a value read between the write and the
  commit is never kept;
- a value is never stored from a connection with uncommitted writes;
- writes made by another process are noticed through the database files (size and change
  time of the .db and -wal files);
- init_engine / dispose_engine (start, restore of a backup, tests) forget everything.

Callers do not cache values that depend on the clock (overdue, "recent", "stale" filters).
The cache is small (LRU, MAX_ENTRIES) and lives in memory only.
"""
import os
import re
import threading
from collections import OrderedDict
from typing import Any, Callable, Hashable, Iterable, Optional

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import Pool

MAX_ENTRIES = 256
ANY = "*"  # writes whose table is unknown
WROTE = "ps_query_cache_wrote"

_WRITE_TARGET = re.compile(
    r"^\s*(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)"
    r"\s+[\"`\[]?(\w+)", re.IGNORECASE)

_lock = threading.Lock()
_generations: dict[str, int] = {}
_entries: "OrderedDict[Hashable, tuple[Any, Any]]" = OrderedDict()
_installed = False
_stats = {"hits": 0, "misses": 0}


def _bump(tables: Iterable[str]) -> None:
    with _lock:
        for table in tables:
            _generations[table] = _generations.get(table, 0) + 1


def written_table(statement: str) -> Optional[str]:
    """The table a write statement changes, ANY when unknown, None for a read."""
    head = statement.lstrip()[:16].upper()
    if head.startswith(("SELECT", "SAVEPOINT", "RELEASE", "ROLLBACK TO")):
        return None
    match = _WRITE_TARGET.match(statement)
    return match.group(1).lower() if match else ANY


def _after_execute(conn, cursor, statement, parameters, context, executemany) -> None:
    table = written_table(statement)
    if table is None:
        return
    _bump((table,))
    try:
        info = conn.connection.info  # kept with the pooled DBAPI connection
    except Exception:  # noqa: BLE001 - a closed / detached connection: the bump is enough
        return
    info.setdefault(WROTE, set()).add(table)


def _checkin(dbapi_connection, connection_record) -> None:
    """The connection's transaction has ended (commit or rollback): bump again."""
    if connection_record is None:
        return
    tables = connection_record.info.pop(WROTE, None)
    if tables:
        _bump(tables)


def install() -> None:
    """Listen to every engine of the process (idempotent)."""
    global _installed
    with _lock:
        if _installed:
            return
        _installed = True
    event.listen(Engine, "after_cursor_execute", _after_execute)
    event.listen(Pool, "checkin", _checkin)


def clear_all() -> None:
    with _lock:
        _entries.clear()
        _generations[ANY] = _generations.get(ANY, 0) + 1


def _file_signature(url: str) -> tuple:
    """Size and change time of the SQLite files (other processes' writes)."""
    if not url.startswith("sqlite") or ":memory:" in url or "mode=memory" in url:
        return ()
    path = url.split("///", 1)[-1].split("?", 1)[0]
    signature = []
    for name in (path, path + "-wal"):
        try:
            stat = os.stat(name)
            signature.append((stat.st_size, stat.st_mtime_ns))
        except OSError:
            signature.append(None)
    return tuple(signature)


def _token(url: str, tables: Optional[tuple[str, ...]]) -> tuple:
    with _lock:
        if tables is None:
            generations = tuple(sorted(_generations.items()))
        else:
            generations = (_generations.get(ANY, 0),
                           *(_generations.get(table, 0) for table in tables))
    return generations, _file_signature(url)


def _has_uncommitted_writes(db: Session) -> bool:
    try:
        return bool(db.connection().connection.info.get(WROTE))
    except Exception:  # noqa: BLE001 - unknown state: do not keep the value
        return True


def cached(db: Session, key: Hashable, compute: Callable[[], Any], *,
           tables: Optional[tuple[str, ...]] = None) -> Any:
    """compute() once per database state. tables: what the value depends on (None: all)."""
    if not _installed:
        return compute()
    url = str(db.get_bind().url)
    full_key = (url, key)
    token = _token(url, tables)
    with _lock:
        entry = _entries.get(full_key)
        if entry is not None and entry[0] == token:
            _entries.move_to_end(full_key)
            _stats["hits"] += 1
            return entry[1]
        _stats["misses"] += 1
    value = compute()
    if _has_uncommitted_writes(db) or _token(url, tables) != token:
        return value  # the data changed meanwhile: use the value once, do not keep it
    with _lock:
        _entries[full_key] = (token, value)
        _entries.move_to_end(full_key)
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)
    return value


def peek(db: Session, key: Hashable, *, tables: Optional[tuple[str, ...]] = None,
         default: Any = None) -> Any:
    """The value cached() keeps for key in the current database state, or default.

    Nothing is computed: for callers that have a cheaper way when the value is not known."""
    if not _installed:
        return default
    url = str(db.get_bind().url)
    full_key = (url, key)
    token = _token(url, tables)
    with _lock:
        entry = _entries.get(full_key)
        if entry is not None and entry[0] == token:
            _entries.move_to_end(full_key)
            _stats["hits"] += 1
            return entry[1]
    return default


def stats() -> dict:
    with _lock:
        return {**_stats, "entries": len(_entries)}
