"""The on-disk contract between the main app and the public demo server (stdlib only).

PUBLIC_SITE_DIR/
    sites/{token}/index.html, assets/..., site.json   one folder per published demo
    feedback.db                                       feedback and view counts (SQLite)
    secret.key                                        form-token key of the public server

The main app writes sites/ (atomically: a temporary folder renamed into place) and reads
and clears feedback.db; the public server only reads sites/ and writes feedback.db.
site.json lists every file of the site: nothing else under the folder is ever served.
"""
import json
import re
import sqlite3
from pathlib import Path
from typing import Optional

SITES = "sites"
FEEDBACK_DB = "feedback.db"
SECRET_FILE = "secret.key"
MANIFEST = "site.json"
MANIFEST_FORMAT = 1
TEMP_PREFIX = ".tmp-"
OLD_PREFIX = ".old-"
# secrets.token_urlsafe(32) gives 43 characters; anything else is never a site.
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
# Paths a site may contain (built by the main app from fixed parts).
# Demo Studio 2.0 (stage 3) added fonts, models and licences of library demos; the old
# folders and names are unchanged.
FILE_RE = re.compile(r"^(index\.html|assets/(css|js|images|fonts|models|licenses)/[A-Za-z0-9][A-Za-z0-9._-]{0,80})$")
REACTIONS = ("LIKE", "CHANGES", "NO")
MAX_COMMENT = 1000
MAX_NAME = 100
MAX_CONTACT = 200

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS feedback (
        uid TEXT PRIMARY KEY,
        token TEXT NOT NULL,
        reaction TEXT NOT NULL,
        comment TEXT,
        name TEXT,
        contact TEXT,
        created_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_feedback_token ON feedback (token)",
    """CREATE TABLE IF NOT EXISTS views (
        token TEXT NOT NULL,
        day TEXT NOT NULL,
        count INTEGER NOT NULL,
        last_at TEXT NOT NULL,
        PRIMARY KEY (token, day))""",
    """CREATE TABLE IF NOT EXISTS nonces (
        nonce TEXT PRIMARY KEY,
        expires_at INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS counters (
        key TEXT PRIMARY KEY,
        day TEXT NOT NULL,
        count INTEGER NOT NULL)""",
)


def sites_dir(root: Path) -> Path:
    return root / SITES


def site_dir(root: Path, token: str) -> Optional[Path]:
    """The folder of a token, None for a malformed token (never a path from outside)."""
    if not isinstance(token, str) or not TOKEN_RE.match(token):
        return None
    return sites_dir(root) / token


def connect(root: Path, *, create: bool = True) -> Optional[sqlite3.Connection]:
    """feedback.db with its tables; None when it does not exist and create is False."""
    path = root / FEEDBACK_DB
    if not create and not path.is_file():
        return None
    root.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA journal_mode=WAL")
    for statement in SCHEMA:
        conn.execute(statement)
    return conn


def read_manifest(folder: Path) -> Optional[dict]:
    """The checked manifest of a site folder, None when missing or invalid."""
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("format") != MANIFEST_FORMAT \
            or data.get("token") != folder.name:
        return None
    files = data.get("files")
    if not isinstance(files, list) or "index.html" not in files \
            or not all(isinstance(f, str) and FILE_RE.match(f) for f in files):
        return None
    data["files"] = list(dict.fromkeys(files))
    data["feedback"] = bool(data.get("feedback"))
    return data
