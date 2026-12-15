"""Which files a package may contain and how their content is checked.

Every file type is allowed by its extension only (whitelist), and the content must match the
type: binary signatures ("magic bytes") for fonts, images and 3D models, valid UTF-8 without
NUL for text. Text files are scanned for references to anything outside the package: an
external URL, protocol-relative URL, CSS @import, JS dynamic import / importScripts /
fetch / XMLHttpRequest / WebSocket / eval. External resources are not approved in the
library at all (no CDN); XML namespace URIs (http://www.w3.org/...) are names, not requests.
SVG must not contain scripts, event handlers, foreignObject or external links.
"""
import re
from dataclasses import dataclass
from typing import Optional

from app.services.template_library.constants import MAX_FILE_BYTES, MAX_JS_BYTES
from app.services.template_library.errors import ResourceError


@dataclass(frozen=True)
class FileType:
    mime: str
    kind: str                       # text | binary | svg
    magic: Optional[tuple] = None   # (offset, bytes) pairs that must all match
    scan: str = ""                  # external-reference scan profile: markup | css | js | json | ""
    limit: int = MAX_FILE_BYTES


TYPES = {
    ".html": FileType("text/html; charset=utf-8", "text", scan="markup"),
    ".css": FileType("text/css; charset=utf-8", "text", scan="css"),
    ".js": FileType("text/javascript; charset=utf-8", "text", scan="js", limit=MAX_JS_BYTES),
    ".json": FileType("application/json", "text", scan="json"),
    ".txt": FileType("text/plain; charset=utf-8", "text"),
    ".md": FileType("text/markdown; charset=utf-8", "text"),
    ".svg": FileType("image/svg+xml", "svg", scan="markup"),
    ".woff2": FileType("font/woff2", "binary", ((0, b"wOF2"),)),
    ".webp": FileType("image/webp", "binary", ((0, b"RIFF"), (8, b"WEBP"))),
    ".png": FileType("image/png", "binary", ((0, b"\x89PNG\r\n\x1a\n"),)),
    ".jpg": FileType("image/jpeg", "binary", ((0, b"\xff\xd8\xff"),)),
    ".jpeg": FileType("image/jpeg", "binary", ((0, b"\xff\xd8\xff"),)),
    ".glb": FileType("model/gltf-binary", "binary", ((0, b"glTF"),)),
}
LICENSED_TYPES = (".woff2", ".webp", ".png", ".jpg", ".jpeg", ".glb", ".svg")   # need a licence record

_NAMESPACE = re.compile(r"https?://www\.w3\.org/[A-Za-z0-9/._#-]*")
_URL = re.compile(r"(?i)\b(?:https?|ftp|wss?):\/\/[^\s\"'`<>)]+")
_PROTOCOL_RELATIVE = re.compile(r"""(?i)(?:url\(\s*["']?|(?:src|href|action|poster|data)\s*=\s*["']?)\s*//""")
_SCANS = {
    "css": [("@import", re.compile(r"(?i)@import\b"))],
    "markup": [
        ("<script src>", re.compile(r"(?i)<script\b[^>]*\bsrc\s*=")),
        ("<link href>", re.compile(r"(?i)<link\b[^>]*\bhref\s*=")),
        ("<iframe>", re.compile(r"(?i)<(?:iframe|object|embed|base)\b")),
        ("javascript: URL", re.compile(r"(?i)javascript:")),
    ],
    "js": [
        ("import()", re.compile(r"\bimport\s*\(")), ("static import", re.compile(r"(?m)^\s*import\s+[^(]")),
        ("importScripts", re.compile(r"\bimportScripts\b")), ("fetch", re.compile(r"\bfetch\s*\(")),
        ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b")), ("WebSocket", re.compile(r"\bWebSocket\b")),
        ("eval", re.compile(r"\beval\s*\(")), ("new Function", re.compile(r"\bnew\s+Function\b")),
        ("sendBeacon", re.compile(r"\bsendBeacon\b")),
    ],
}
_SVG_FORBIDDEN = [("script", re.compile(r"(?i)<script\b")), ("event handler", re.compile(r"(?i)\son[a-z]+\s*=")),
                  ("foreignObject", re.compile(r"(?i)<foreignObject\b"))]


def file_type(rel: str) -> FileType:
    suffix = "." + rel.rsplit(".", 1)[-1].lower() if "." in rel.rsplit("/", 1)[-1] else ""
    try:
        return TYPES[suffix]
    except KeyError:
        raise ResourceError(f"Тип файла не дозволений: {rel!r}") from None


def check_content(rel: str, data: bytes) -> FileType:
    """Type of the file if its content is acceptable, else ResourceError with the reasons."""
    kind = file_type(rel)
    problems = []
    if len(data) > kind.limit:
        problems.append(f"файл завеликий ({len(data)} Б, максимум {kind.limit})")
    if kind.kind == "binary":
        if not all(data[offset:offset + len(sig)] == sig for offset, sig in kind.magic):
            problems.append("вміст не відповідає типу файла (сигнатура)")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            problems.append("текстовий файл не в UTF-8")
            text = ""
        if "\x00" in text:
            problems.append("текстовий файл містить NUL")
        problems += external_references(text, kind.scan)
        if kind.kind == "svg":
            problems += [f"SVG містить {name}" for name, rx in _SVG_FORBIDDEN if rx.search(text)]
    if problems:
        raise ResourceError(f"Файл {rel!r} не прийнято", problems)
    return kind


def external_references(text: str, profile: str) -> list[str]:
    if not profile:
        return []
    cleaned = _NAMESPACE.sub("", text)
    problems = [f"зовнішнє посилання {m.group(0)[:80]!r} (не погоджено)" for m in _URL.finditer(cleaned)][:5]
    if _PROTOCOL_RELATIVE.search(cleaned):
        problems.append("посилання без протоколу (//...) на зовнішній ресурс")
    for name, rx in _SCANS.get(profile, []):
        if rx.search(cleaned):
            problems.append(f"заборонена конструкція: {name}")
    return problems
