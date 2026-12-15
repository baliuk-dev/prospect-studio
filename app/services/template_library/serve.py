"""Reading one library file for a future HTTP route (/demo-studio/library/...).

Nothing is served by the app yet (stage 2). This is the single place the future route will
call: ids, versions and the path are checked, the package must be usable, the file must be
listed in its manifest with a servable role, it is re-hashed on every read (a cache keyed by
path, size and modification time avoids re-hashing unchanged files) and its content must
match its type. Headers follow stage 0: nosniff, cross-origin resource policy (the preview
runs in a sandboxed frame with an opaque origin), CORS for fonts, an immutable cache for
released packages, and a CSP that makes the response inert if opened directly.
"""
from dataclasses import dataclass

from app.services.template_library.checksums import sha256
from app.services.template_library.errors import IntegrityError, NotFoundError
from app.services.template_library.paths import check_id, check_relpath, check_version, resolve_inside
from app.services.template_library.registry import Registry
from app.services.template_library.resources import check_content

SERVABLE_ROLES = ("render", "license", "media")
# Used by the renderer on the server only, never loaded by a page (stage 4: not served at all).
SERVER_ONLY = ("sections/", "components/", "config/", "source/")
SERVER_ONLY_TYPES = (".html", ".json", ".md")
KINDS = ("template", "engine", "vendor", "font")


@dataclass(frozen=True)
class Served:
    data: bytes
    mime: str
    headers: dict


class ResourceReader:
    def __init__(self, registry: Registry) -> None:
        self.registry = registry
        self._hashes: dict = {}

    def _sha(self, path) -> str:
        stat = path.stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        if key not in self._hashes:
            self._hashes[key] = sha256(path.read_bytes())
        return self._hashes[key]

    def read(self, kind: str, package_id: str, version: str, rel: str, *, allow_draft: bool = False) -> Served:
        if kind not in KINDS:
            raise NotFoundError("невідомий вид пакета")
        check_id(package_id)
        check_version(version)
        check_relpath(rel)
        entry = self.registry.get(kind, package_id, version, allow_draft=allow_draft)
        meta = entry.manifest.files.get(rel)
        if meta is None or meta.role not in SERVABLE_ROLES or rel.startswith(SERVER_ONLY) or rel.endswith(SERVER_ONLY_TYPES):
            raise NotFoundError(f"файла {rel} у пакеті немає")
        path = resolve_inside(entry.path, rel)
        if not path.is_file() or self._sha(path) != meta.sha256:
            raise IntegrityError(f"{entry.key.label}: файл {rel} змінено або видалено")
        data = path.read_bytes()
        if sha256(data) != meta.sha256:                       # changed between stat and read
            raise IntegrityError(f"{entry.key.label}: файл {rel} змінено")
        kind_info = check_content(rel, data)
        headers = {
            "Content-Type": kind_info.mime,
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Access-Control-Allow-Origin": "*",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "public, max-age=31536000, immutable" if entry.status != "draft" else "no-store",
        }
        return Served(data=data, mime=kind_info.mime, headers=headers)
