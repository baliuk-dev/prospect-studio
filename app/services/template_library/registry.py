"""Discovery of library packages, versions, compatibility and the release lock.

The registry scans the store once (refresh() rescans): every templates/<id>/<version>/ and
shared/<engine|vendor|fonts>/<id>/<version>/ is validated completely. A package is usable
only if it is valid, its dependencies are usable and compatible, and — for released or
deprecated packages — its render hash equals the one in library.lock.json. A released
package therefore never changes: changing a byte (or re-sealing the manifest) makes it
unusable until it is released as a NEW version. Problems are collected, never hidden;
an unusable package is never served or rendered.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app.services.template_library import constants as C
from app.services.template_library.errors import CompatibilityError, IntegrityError, LibraryError, NotFoundError
from app.services.template_library.paths import ID, SEMVER, check_id, check_version, version_key
from app.services.template_library.validate import Report, validate_package

# Third-party code approved for the library (decision of 2026-11-08): exact versions only.
APPROVED_VENDORS = {"three": "0.187.0"}


@dataclass(frozen=True)
class PackageKey:
    kind: str           # template | engine | vendor | font
    id: str
    version: str

    @property
    def label(self) -> str:
        return f"{self.kind}:{self.id}@{self.version}"

    def folder(self, root: Path) -> Path:
        if self.kind == "template":
            return root / "templates" / self.id / self.version
        return root / "shared" / C.SHARED_DIRS[self.kind] / self.id / self.version


@dataclass
class Entry:
    key: PackageKey
    report: Report
    status: str = "invalid"                    # draft | released | deprecated | invalid
    problems: list = field(default_factory=list)

    @property
    def manifest(self):
        return self.report.manifest

    @property
    def package_hash(self) -> Optional[str]:
        return self.report.package_hash

    @property
    def path(self) -> Path:
        return self.report.path

    @property
    def usable(self) -> bool:
        return self.report.ok and not self.problems


def read_lock(root: Path) -> dict:
    path = root / C.LOCK_FILE
    if not path.exists():
        return {"format": C.LIBRARY_FORMAT, "packages": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != C.LIBRARY_FORMAT or not isinstance(data.get("packages"), dict):
        raise LibraryError("library.lock.json пошкоджений або іншого формату")
    return data


class Registry:
    def __init__(self, root: Path = C.STORE_DIR) -> None:
        self.root = Path(root)
        self.refresh()

    # ---------- scanning ----------

    def refresh(self) -> None:
        self.entries: dict[PackageKey, Entry] = {}
        self.problems: dict[str, list] = {}
        try:
            self.lock = read_lock(self.root)
        except (LibraryError, ValueError) as exc:
            self.lock = {"format": C.LIBRARY_FORMAT, "packages": {}}
            self.problems["lock"] = [str(exc)]
        for kind, folder in [("template", self.root / "templates")] + \
                [(k, self.root / "shared" / d) for k, d in C.SHARED_DIRS.items()]:
            self._scan(kind, folder)
        self._check_lock()
        for entry in self.entries.values():            # every problem is reported, not only the first
            if entry.report.ok:
                entry.problems += self._compatibility(entry, set())

    def _note(self, where: str, problem: str) -> None:
        self.problems.setdefault(where, []).append(problem)

    def _scan(self, kind: str, folder: Path) -> None:
        if not folder.is_dir():
            return
        for item in sorted(folder.iterdir()):
            if item.is_file() and item.name == "README.md":
                continue
            if item.is_symlink() or not item.is_dir() or not ID.match(item.name):
                self._note(f"{kind}:{item.name}", "зайвий файл або тека з недопустимою назвою")
                continue
            for version in sorted(item.iterdir()):
                if version.is_symlink() or not version.is_dir() or not SEMVER.match(version.name):
                    self._note(f"{kind}:{item.name}/{version.name}", "зайвий файл або тека не x.y.z")
                    continue
                key = PackageKey(kind, item.name, version.name)
                report = validate_package(version, kind)
                entry = Entry(key=key, report=report)
                if report.ok:
                    entry.status = report.manifest.status
                else:
                    self._note(key.label, f"{len(report.errors)} помилок: " + "; ".join(report.errors[:5]))
                self.entries[key] = entry

    def _check_lock(self) -> None:
        locked = self.lock["packages"]
        for entry in self.entries.values():
            label = entry.key.label
            if not entry.report.ok:
                continue
            record = locked.get(label)
            if entry.status in ("released", "deprecated"):
                if record is None:
                    entry.problems.append("випущену версію не зафіксовано в library.lock.json")
                elif record.get("render") != entry.package_hash:
                    entry.problems.append("випущена версія змінена: хеш не збігається з library.lock.json "
                                          "(зміни можливі лише новою версією)")
                elif record.get("media") != entry.report.media_hash:
                    entry.report.warnings.append("прев'ю змінено після випуску (на сайти не впливає)")
        present = {e.key.label for e in self.entries.values()}
        for label in locked:
            if label not in present:
                self._note(label, "випущений пакет зник зі сховища (його демо не можна відтворити)")

    # ---------- compatibility ----------

    def _compatibility(self, entry: Entry, seen: set) -> list[str]:
        problems = []
        manifest = entry.manifest
        if entry.key in seen:
            return [f"циклічна залежність через {entry.key.label}"]
        seen = seen | {entry.key}
        if entry.key.kind == "template":
            if manifest.compat.library_format != C.LIBRARY_FORMAT:
                problems.append(f"формат бібліотеки {manifest.compat.library_format} не підтримується")
            if manifest.compat.spec not in C.SUPPORTED_SPECS:
                problems.append(f"формат site_spec {manifest.compat.spec} не підтримується")
            deps = manifest.dependencies
        else:
            deps = manifest.requires
            if entry.key.kind == "vendor":
                approved = APPROVED_VENDORS.get(entry.key.id)
                if approved != manifest.upstream_version:
                    problems.append(f"сторонній код {entry.key.id} {manifest.upstream_version} не погоджено "
                                    f"(погоджено: {approved or 'нічого'})")
        for dep in deps:
            key = PackageKey(dep.kind, dep.id, dep.version)
            target = self.entries.get(key)
            if target is None:
                problems.append(f"залежності {key.label} немає в бібліотеці")
                continue
            if not target.report.ok or target.problems:
                problems.append(f"залежність {key.label} непридатна")
                continue
            if target.status == "draft" and entry.status != "draft":
                problems.append(f"випущена версія залежить від чернетки {key.label}")
            problems += [f"{key.label}: {p}" for p in self._compatibility(target, seen)]
        if entry.key.kind == "template" and manifest.scene:
            vendors = {k.id for k in self.closure(entry, check=False) if k.kind == "vendor"}
            if "three" not in vendors:
                problems.append("3D-сцена потребує залежності vendor three (через engine або напряму)")
        return problems

    def closure(self, entry: Entry, *, check: bool = True) -> list[PackageKey]:
        """All packages the entry needs, dependencies first, each once (deterministic order)."""
        order: list[PackageKey] = []

        def visit(e: Entry, depth: int):
            if depth > 8:
                raise CompatibilityError("занадто глибокі залежності")
            deps = e.manifest.dependencies if e.key.kind == "template" else e.manifest.requires
            for dep in sorted(deps, key=lambda d: (d.kind, d.id)):
                key = PackageKey(dep.kind, dep.id, dep.version)
                target = self.entries.get(key)
                if target is None or not target.report.ok:
                    if check:
                        raise NotFoundError(f"залежності {key.label} немає або вона пошкоджена")
                    continue
                visit(target, depth + 1)
                if key not in order:
                    order.append(key)

        visit(entry, 0)
        return order

    # ---------- lookups ----------

    def get(self, kind: str, package_id: str, version: str, *, allow_draft: bool = False) -> Entry:
        check_id(package_id)
        check_version(version)
        entry = self.entries.get(PackageKey(kind, package_id, version))
        if entry is None:
            raise NotFoundError(f"{kind}:{package_id}@{version} немає в бібліотеці")
        if not entry.report.ok:
            raise IntegrityError(f"{entry.key.label} пошкоджений", entry.report.errors)
        if entry.problems:
            cls = IntegrityError if any("хеш" in p or "змін" in p for p in entry.problems) else CompatibilityError
            raise cls(f"{entry.key.label} непридатний", entry.problems)
        if entry.status == "draft" and not allow_draft:
            raise NotFoundError(f"{entry.key.label} — чернетка (не для демо клієнтів)")
        return entry

    def get_template(self, template_id: str, version: str, *, allow_draft: bool = False) -> Entry:
        return self.get("template", template_id, version, allow_draft=allow_draft)

    def versions(self, template_id: str) -> list[dict]:
        rows = [e for k, e in self.entries.items() if k.kind == "template" and k.id == template_id]
        return [{"version": e.key.version, "status": e.status, "usable": e.usable, "package_hash": e.package_hash}
                for e in sorted(rows, key=lambda e: version_key(e.key.version))]

    def latest(self, template_id: str) -> Entry:
        """The newest released, not deprecated, usable version (what a NEW demo gets)."""
        candidates = [e for k, e in self.entries.items()
                      if k.kind == "template" and k.id == template_id and e.usable and e.status == "released"]
        if not candidates:
            raise NotFoundError(f"шаблону {template_id} немає серед випущених")
        return max(candidates, key=lambda e: version_key(e.key.version))

    def catalog(self, *, category: Optional[str] = None, include_drafts: bool = False) -> list[dict]:
        """One row per template id for a gallery: the version a new demo would get."""
        ids = sorted({k.id for k in self.entries if k.kind == "template"})
        rows = []
        for template_id in ids:
            usable = [e for k, e in self.entries.items() if k.kind == "template" and k.id == template_id and e.usable
                      and (e.status == "released" or (include_drafts and e.status == "draft"))]
            if not usable:
                continue
            entry = max(usable, key=lambda e: version_key(e.key.version))
            m = entry.manifest
            if category and category not in m.categories:
                continue
            rows.append({"id": m.id, "version": m.version, "status": m.status, "title": m.title.model_dump(),
                         "tagline": m.tagline.model_dump(), "categories": list(m.categories), "tags": list(m.tags),
                         "palettes": list(m.palettes), "scene": bool(m.scene), "package_hash": entry.package_hash,
                         "versions": [v["version"] for v in self.versions(template_id)]})
        return rows

    def summary(self) -> dict:
        return {"root": str(self.root), "packages": {e.key.label: {"status": e.status, "usable": e.usable,
                "hash": e.package_hash, "problems": e.problems + e.report.errors, "warnings": e.report.warnings}
                for e in self.entries.values()}, "problems": self.problems}
