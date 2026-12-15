"""feedback.db of the public server: feedback rows, view counts, used nonces, daily caps.

One connection guarded by a lock (the server is one process; Starlette runs these calls in
its thread pool). Every write is a short IMMEDIATE transaction, so the main app's import
(which reads and deletes rows) never sees half of a write.
"""
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.public_server.layout import connect

# Daily caps (UTC days) and the most feedback rows waiting for the app's import.
PER_DEMO_DAILY = 20
TOTAL_DAILY = 200
MAX_PENDING = 1000
VIEW_KEYS_FLUSH = 2000


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = None
        self._views: dict[tuple[str, str], list] = {}
        self._views_lock = threading.Lock()

    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            conn = connect(self.root)
            conn.close()  # tables created; reopen for this thread pool
            self._conn = sqlite3.connect(self.root / "feedback.db", timeout=5.0,
                                         isolation_level=None, check_same_thread=False)
            self._conn.execute("PRAGMA busy_timeout=5000")
        return self._conn

    def open(self) -> None:
        with self._lock:
            self._db()

    def close(self) -> None:
        self.flush_views()
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _reset(self) -> None:
        """After an error (e.g. the file was removed) the next call reconnects."""
        if self._conn is not None:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
        self._conn = None

    def accept(self, token: str, nonce: str, reaction: str, comment: Optional[str],
               name: Optional[str], contact: Optional[str], *,
               per_demo: int = PER_DEMO_DAILY, total: int = TOTAL_DAILY,
               max_pending: int = MAX_PENDING) -> Optional[str]:
        """Store one feedback. None = stored, else the refusal: "nonce" | "limit"."""
        day = _day()
        with self._lock:
            try:
                conn = self._db()
                conn.execute("BEGIN IMMEDIATE")
                try:
                    now = int(time.time())
                    conn.execute("DELETE FROM nonces WHERE expires_at < ?", (now,))
                    try:
                        conn.execute("INSERT INTO nonces (nonce, expires_at) VALUES (?, ?)",
                                     (nonce, now + 3 * 3600))
                    except sqlite3.IntegrityError:
                        conn.execute("ROLLBACK")
                        return "nonce"
                    pending = conn.execute("SELECT count(*) FROM feedback").fetchone()[0]
                    if pending >= max_pending:
                        conn.execute("ROLLBACK")
                        return "limit"
                    for key, cap in ((f"t:{token}", per_demo), ("all", total)):
                        row = conn.execute("SELECT day, count FROM counters WHERE key = ?",
                                           (key,)).fetchone()
                        count = row[1] if row and row[0] == day else 0
                        if count >= cap:
                            conn.execute("ROLLBACK")
                            return "limit"
                        conn.execute("INSERT INTO counters (key, day, count) VALUES (?, ?, ?) "
                                     "ON CONFLICT(key) DO UPDATE SET day = excluded.day, "
                                     "count = excluded.count", (key, day, count + 1))
                    conn.execute("DELETE FROM counters WHERE day < ?", (day,))
                    conn.execute(
                        "INSERT INTO feedback (uid, token, reaction, comment, name, contact, "
                        "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (secrets.token_hex(16), token, reaction, comment, name, contact,
                         _now_iso()))
                    conn.execute("COMMIT")
                    return None
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
            except sqlite3.Error:
                self._reset()
                raise

    # ----- views: counted in memory, written in batches -----
    def add_view(self, token: str) -> None:
        key = (token, _day())
        with self._views_lock:
            item = self._views.setdefault(key, [0, ""])
            item[0] += 1
            item[1] = _now_iso()
            size = len(self._views)
        if size >= VIEW_KEYS_FLUSH:
            self.flush_views()

    def flush_views(self) -> int:
        with self._views_lock:
            pending, self._views = self._views, {}
        if not pending:
            return 0
        with self._lock:
            try:
                conn = self._db()
                conn.execute("BEGIN IMMEDIATE")
                for (token, day), (count, last_at) in pending.items():
                    conn.execute(
                        "INSERT INTO views (token, day, count, last_at) VALUES (?, ?, ?, ?) "
                        "ON CONFLICT(token, day) DO UPDATE SET count = count + excluded.count, "
                        "last_at = excluded.last_at", (token, day, count, last_at))
                conn.execute("COMMIT")
                return len(pending)
            except sqlite3.Error:
                self._reset()
                with self._views_lock:  # keep them for the next flush
                    for key, (count, last_at) in pending.items():
                        item = self._views.setdefault(key, [0, last_at])
                        item[0] += count
                        item[1] = max(item[1], last_at)
                return 0
