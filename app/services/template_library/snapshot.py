"""Exact reproduction of a template version.

A demo of the new format pins a TemplateRef: template id, version and the render hash of
that version (spec v2 field "library"). take() rebuilds, from the store, the complete set of
bytes that version renders with — its own files and every dependency (engine, vendor code,
fonts), each re-read and re-hashed — and refuses if anything differs from what was pinned.
to_zip() writes that set as a deterministic archive (same snapshot -> same bytes); read_zip()
checks such an archive and gives the same snapshot back: a template version can be kept,
moved and reproduced outside the app. Previews (media) are not part of a snapshot.
"""
import io
import json
import zipfile
from dataclasses import dataclass
from typing import Optional

from app.services.template_library import constants as C
from app.services.template_library.checksums import canonical, render_hash, sha256
from app.services.template_library.errors import IntegrityError, LibraryError
from app.services.template_library.paths import check_id, check_relpath, check_version
from app.services.template_library.registry import Entry, PackageKey, Registry

ZIP_DATE = (2026, 1, 1, 0, 0, 0)
SNAPSHOT_FORMAT = "ps-template-snapshot/1"


@dataclass(frozen=True)
class TemplateRef:
    id: str
    version: str
    package_hash: str

    def to_dict(self) -> dict:
        return {"template": self.id, "version": self.version, "package_hash": self.package_hash}

    @classmethod
    def from_dict(cls, data: dict) -> "TemplateRef":
        if not isinstance(data, dict) or set(data) != {"template", "version", "package_hash"}:
            raise LibraryError("посилання на шаблон має поля template, version, package_hash")
        digest = data["package_hash"]
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise LibraryError("package_hash має бути sha256")
        return cls(check_id(data["template"]), check_version(data["version"]), digest)


def ref_for(entry: Entry) -> TemplateRef:
    return TemplateRef(entry.key.id, entry.key.version, entry.package_hash)


@dataclass(frozen=True)
class Snapshot:
    ref: TemplateRef
    packages: tuple                 # ((label, render hash), ...) template first, then dependencies
    files: dict                     # logical path -> bytes ("template/...", "engine/core/1.0.0/...")
    manifests: dict                 # label -> raw manifest dict

    @property
    def snapshot_hash(self) -> str:
        listing = sorted((path, sha256(data)) for path, data in self.files.items())
        return sha256(canonical({"format": SNAPSHOT_FORMAT, "packages": list(self.packages), "files": listing}))

    def manifest(self, label: Optional[str] = None) -> dict:
        return self.manifests[label or self.packages[0][0]]


def logical_prefix(key: PackageKey) -> str:
    return "template" if key.kind == "template" else f"{key.kind}/{key.id}/{key.version}"


def _read_package(entry: Entry) -> dict:
    """Files of a package with role render / license, re-read and re-hashed now."""
    out = {}
    for rel, meta in sorted(entry.manifest.files.items()):
        if meta.role == "media":
            continue
        data = (entry.path / rel).read_bytes()
        if sha256(data) != meta.sha256 or len(data) != meta.size:
            raise IntegrityError(f"{entry.key.label}: файл {rel} змінено після перевірки")
        out[f"{logical_prefix(entry.key)}/{rel}"] = data
    return out


def take(registry: Registry, ref: TemplateRef, *, allow_draft: bool = False) -> Snapshot:
    entry = registry.get_template(ref.id, ref.version, allow_draft=allow_draft)
    if entry.package_hash != ref.package_hash:
        raise IntegrityError(f"шаблон {ref.id} {ref.version} відрізняється від того, з яким створено демо",
                             [f"очікувався {ref.package_hash[:16]}…, у бібліотеці {entry.package_hash[:16]}…"])
    keys = [entry.key] + registry.closure(entry)
    files, manifests, packages = {}, {}, []
    for key in keys:
        dep = entry if key == entry.key else registry.get(key.kind, key.id, key.version, allow_draft=allow_draft)
        files.update(_read_package(dep))
        manifests[key.label] = dep.report.raw
        packages.append((key.label, dep.package_hash))
        if render_hash(dep.report.raw) != dep.package_hash:
            raise IntegrityError(f"{key.label}: маніфест змінено після перевірки")
    return Snapshot(ref=ref, packages=tuple(packages), files=files, manifests=manifests)


def to_zip(snapshot: Snapshot) -> bytes:
    """Deterministic archive: sorted entries, fixed dates and permissions."""
    buffer = io.BytesIO()
    index = {"format": SNAPSHOT_FORMAT, "ref": snapshot.ref.to_dict(), "packages": [list(p) for p in snapshot.packages],
             "snapshot_hash": snapshot.snapshot_hash}
    entries = [("snapshot.json", json.dumps(index, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"))]
    entries += [(f"manifests/{label.replace(':', '__').replace('@', '__')}.json", canonical(raw))
                for label, raw in sorted(snapshot.manifests.items())]
    entries += sorted(snapshot.files.items())
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data, compresslevel=9)
    return buffer.getvalue()


def read_zip(data: bytes) -> Snapshot:
    """A snapshot archive checked completely: every file against its manifest, hashes recomputed."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise IntegrityError("архів знімка пошкоджений") from exc
    names = archive.namelist()
    if len(names) != len(set(names)):
        raise IntegrityError("в архіві повторюються імена")
    for name in names:
        check_relpath(name, max_depth=10)        # package prefix (3) + path inside the package
    index = json.loads(archive.read("snapshot.json"))
    if index.get("format") != SNAPSHOT_FORMAT:
        raise IntegrityError("невідомий формат знімка")
    ref = TemplateRef.from_dict(index["ref"])
    packages = tuple((label, digest) for label, digest in index["packages"])
    manifests, files = {}, {}
    for label, digest in packages:
        raw = json.loads(archive.read(f"manifests/{label.replace(':', '__').replace('@', '__')}.json"))
        if render_hash(raw) != digest:
            raise IntegrityError(f"{label}: маніфест в архіві змінено")
        manifests[label] = raw
        kind, rest = label.split(":", 1)
        package_id, version = rest.split("@")
        prefix = logical_prefix(PackageKey(kind, package_id, version))
        for rel, meta in raw["files"].items():
            if meta.get("role") == "media":
                continue
            content = archive.read(f"{prefix}/{rel}")
            if sha256(content) != meta["sha256"]:
                raise IntegrityError(f"{label}: файл {rel} в архіві змінено")
            files[f"{prefix}/{rel}"] = content
    expected = {n for n in names if n != "snapshot.json" and not n.startswith("manifests/")}
    if expected != set(files):
        raise IntegrityError("в архіві є зайві файли або бракує файлів")
    if packages[0] != (f"template:{ref.id}@{ref.version}", ref.package_hash):
        raise IntegrityError("знімок не відповідає своєму посиланню на шаблон")
    snapshot = Snapshot(ref=ref, packages=packages, files=files, manifests=manifests)
    if snapshot.snapshot_hash != index.get("snapshot_hash"):
        raise IntegrityError("хеш знімка не збігається")
    return snapshot


def verify(registry: Registry, ref: TemplateRef) -> str:
    """The snapshot hash if the pinned version can still be reproduced exactly (else raises)."""
    return take(registry, ref, allow_draft=True).snapshot_hash


__all__ = ["TemplateRef", "Snapshot", "ref_for", "take", "to_zip", "read_zip", "verify", "C"]
