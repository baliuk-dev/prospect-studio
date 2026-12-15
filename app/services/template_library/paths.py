"""Safe relative paths inside a package.

A path in a manifest (or in a request) is accepted only if it is a plain relative POSIX
path of short ASCII segments: no "..", no absolute paths, no drive letters, no backslashes,
no empty or hidden segments, no Windows device names, no trailing dots or spaces, limited
depth. On disk it must resolve inside the package, through no symbolic link or junction.
"""
import re
from pathlib import Path

from app.services.template_library.constants import MAX_DEPTH
from app.services.template_library.errors import UnsafePathError

SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
ID = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
SEMVER = re.compile(r"^(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})$")
_DEVICES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def check_relpath(rel: object, max_depth: int = MAX_DEPTH) -> str:
    """The path itself (normalised to str) or UnsafePathError."""
    if not isinstance(rel, str) or not rel:
        raise UnsafePathError("Шлях порожній або не рядок")
    if len(rel) > 300 or "\\" in rel or "\x00" in rel or rel.startswith("/") or ":" in rel:
        raise UnsafePathError(f"Недопустимий шлях: {rel!r}")
    parts = rel.split("/")
    if len(parts) > max_depth:
        raise UnsafePathError(f"Занадто глибокий шлях: {rel!r}")
    for part in parts:
        if part in ("", ".", "..") or not SEGMENT.match(part) or part.endswith("."):
            raise UnsafePathError(f"Недопустима частина шляху {part!r} у {rel!r}")
        if part.split(".")[0].lower() in _DEVICES:
            raise UnsafePathError(f"Зарезервована назва пристрою у {rel!r}")
    return rel


def resolve_inside(root: Path, rel: str) -> Path:
    """The file for `rel` under `root`; refuses links and anything that ends up outside."""
    check_relpath(rel)
    root = root.resolve(strict=True)
    current = root
    for part in rel.split("/"):
        current = current / part
        if current.is_symlink() or _is_junction(current):
            raise UnsafePathError(f"Символьне посилання в шляху: {rel!r}")
    resolved = current.resolve(strict=False)
    if root != resolved and root not in resolved.parents:
        raise UnsafePathError(f"Шлях виходить за межі пакета: {rel!r}")
    return resolved


def _is_junction(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)   # Python 3.12+
    try:
        return bool(is_junction()) if is_junction else False
    except OSError:
        return False


def check_id(value: str, what: str = "ID") -> str:
    if not isinstance(value, str) or not ID.match(value):
        raise UnsafePathError(f"Некоректний {what}: {value!r}")
    return value


def check_version(value: str) -> str:
    if not isinstance(value, str) or not SEMVER.match(value):
        raise UnsafePathError(f"Некоректна версія: {value!r} (потрібно x.y.z)")
    return value


def version_key(value: str) -> tuple[int, int, int]:
    major, minor, patch = (int(p) for p in check_version(value).split("."))
    return major, minor, patch
