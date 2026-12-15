"""Site folders of the public demo server: written atomically, removed safely.

A publication is built in PUBLIC_SITE_DIR/sites/.tmp-<random>/ and then renamed to
sites/{token}/ (the old folder is first renamed aside), so the public server never sees
a half-written site. Every path is built here from the token (checked by TOKEN_RE) and
fixed names; removal only touches direct children of sites/.
"""
import json
import logging
import os
import secrets
import shutil
import time
from datetime import datetime
from pathlib import Path

from app.core.config import Settings
from app.public_server.layout import (
    MANIFEST,
    MANIFEST_FORMAT,
    OLD_PREFIX,
    TEMP_PREFIX,
    TOKEN_RE,
    site_dir,
    sites_dir,
)
from app.services.demo_studio.export import SiteBundle

logger = logging.getLogger(__name__)
RENAME_TRIES = 5


class PublishFilesError(OSError):
    pass


def root(settings: Settings) -> Path:
    return settings.effective_public_site_dir


def _rename(source: Path, target: Path) -> None:
    """os.replace with a few retries (Windows refuses while a file is being read)."""
    for attempt in range(RENAME_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == RENAME_TRIES - 1:
                raise
            time.sleep(0.2 * (attempt + 1))


def _remove_tree(folder: Path) -> None:
    """Remove a direct child of a sites/ folder (never anything else)."""
    if folder.parent.name != "sites":
        return
    if folder.is_symlink():
        folder.unlink(missing_ok=True)
        return
    if folder.is_dir() and folder.resolve().parent == folder.parent.resolve():
        shutil.rmtree(folder, ignore_errors=True)


def write_site(settings: Settings, token: str, bundle: SiteBundle, *, feedback: bool,
               revision: int, published_at: datetime) -> list[str]:
    """Write (or replace) the folder of a token; returns the list of its files."""
    target = site_dir(root(settings), token)
    if target is None:
        raise ValueError("bad token")
    base = sites_dir(root(settings))
    base.mkdir(parents=True, exist_ok=True)
    temp = base / f"{TEMP_PREFIX}{secrets.token_hex(8)}"
    files = ["index.html", "assets/css/style.css", "assets/js/main.js"]
    try:
        (temp / "assets" / "css").mkdir(parents=True)
        (temp / "assets" / "js").mkdir()
        (temp / "index.html").write_text(bundle.result.html, encoding="utf-8")
        (temp / "assets/css/style.css").write_text(bundle.result.css, encoding="utf-8")
        (temp / "assets/js/main.js").write_text(bundle.result.js, encoding="utf-8")
        if bundle.images:
            (temp / "assets" / "images").mkdir()
        for name, source in bundle.images:
            shutil.copyfile(source, temp / "assets" / "images" / name)
            files.append(f"assets/images/{name}")
        for item in bundle.extra:          # Demo Studio 2.0 library files (none for old demos)
            extra_file = temp / item.path
            extra_file.parent.mkdir(parents=True, exist_ok=True)
            extra_file.write_bytes(item.data)
            files.append(item.path)
        manifest = {"format": MANIFEST_FORMAT, "token": token, "feedback": bool(feedback),
                    "revision": revision, "published_at": published_at.isoformat(),
                    "files": files}
        (temp / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
        old = None
        if target.exists():
            old = base / f"{OLD_PREFIX}{secrets.token_hex(8)}"
            _rename(target, old)
        try:
            _rename(temp, target)
        except OSError:
            if old is not None:
                _rename(old, target)  # put the previous version back
            raise
        if old is not None:
            _remove_tree(old)
    except OSError as exc:
        _remove_tree(temp)
        logger.exception("Public demo files could not be written")
        raise PublishFilesError(str(exc)) from exc
    return files


def set_feedback_flag(settings: Settings, token: str, feedback: bool) -> bool:
    """Switch the feedback form of a published site (rewrites only site.json)."""
    folder = site_dir(root(settings), token)
    if folder is None or not folder.is_dir():
        return False
    path = folder / MANIFEST
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    manifest["feedback"] = bool(feedback)
    temp = folder / f"{MANIFEST}.{secrets.token_hex(4)}.tmp"
    temp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    _rename(temp, path)
    return True


def remove_site(settings: Settings, token: str) -> None:
    folder = site_dir(root(settings), token)
    if folder is not None:
        _remove_tree(folder)


def site_present(settings: Settings, token: str) -> bool:
    folder = site_dir(root(settings), token)
    return bool(folder is not None and (folder / MANIFEST).is_file())


def folder_tokens(settings: Settings) -> list[str]:
    """Tokens that have a folder (plus leftovers of interrupted writes are cleaned)."""
    base = sites_dir(root(settings))
    if not base.is_dir():
        return []
    tokens = []
    for entry in base.iterdir():
        if entry.name.startswith((TEMP_PREFIX, OLD_PREFIX)):
            if time.time() - entry.stat().st_mtime > 3600:
                _remove_tree(entry)
            continue
        if TOKEN_RE.match(entry.name):
            tokens.append(entry.name)
    return tokens
