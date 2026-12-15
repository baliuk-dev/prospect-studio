"""Validation of one package on disk: the manifest and every byte of every file.

A package is accepted only if:
  - the manifest is a JSON object (UTF-8, <= 256 KB, no duplicate keys) valid for its model;
  - the folder names are its id and version (templates/<id>/<version>, shared/<kind>/<id>/<version>);
  - every listed file is at a safe path inside the package (no traversal, no links), exists,
    has the recorded size and sha256, an allowed type and content matching that type,
    and references nothing outside the package (no CDN, no external URLs);
  - there are no files that the manifest does not list, no links or junctions anywhere;
  - every image, font, model or SVG of a template has a licence record;
  - nothing not yet approved is declared (third-party libraries such as GSAP, external resources).
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from pydantic import ValidationError

from app.services.template_library import constants as C
from app.services.template_library.checksums import media_hash, render_hash, sha256
from app.services.template_library.errors import LibraryError
from app.services.template_library.manifest import SharedManifest, TemplateManifest
from app.services.template_library.paths import _is_junction, resolve_inside
from app.services.template_library.resources import LICENSED_TYPES, check_content


@dataclass
class Report:
    kind: str                                   # template | engine | vendor | font
    path: Path
    manifest: Optional[object] = None           # TemplateManifest | SharedManifest
    raw: Optional[dict] = None
    package_hash: Optional[str] = None          # render hash
    media_hash: Optional[str] = None
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.manifest is not None


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    duplicated = sorted({k for k in keys if keys.count(k) > 1})
    if duplicated:
        raise ValueError(f"ключі повторюються: {', '.join(duplicated)}")
    return dict(pairs)


def read_manifest(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise LibraryError(f"немає маніфесту {path.name}")
    if path.stat().st_size > C.MAX_MANIFEST_BYTES:
        raise LibraryError("маніфест завеликий")
    try:
        data = json.loads(path.read_bytes().decode("utf-8"), object_pairs_hook=_no_duplicates)
    except (UnicodeDecodeError, ValueError) as exc:
        raise LibraryError(f"маніфест пошкоджений: {exc}") from exc
    if not isinstance(data, dict):
        raise LibraryError("маніфест має бути JSON-об'єктом")
    return data


def _pydantic_errors(exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors(include_url=False):
        loc = " → ".join(str(p) for p in e["loc"])
        out.append(f"{loc}: {e['msg']}" if loc else e["msg"])
    return out


def validate_package(directory: Path, kind: str) -> Report:
    directory = Path(directory)
    report = Report(kind=kind, path=directory)
    name = C.TEMPLATE_MANIFEST if kind == "template" else C.SHARED_MANIFEST
    model = TemplateManifest if kind == "template" else SharedManifest
    if directory.is_symlink() or _is_junction(directory):
        report.errors.append("тека пакета — символьне посилання")
        return report
    try:
        raw = read_manifest(directory / name)
    except LibraryError as exc:
        report.errors.append(str(exc))
        return report
    report.raw = raw
    try:
        manifest = model.model_validate(raw)
    except ValidationError as exc:
        report.errors += _pydantic_errors(exc)
        return report
    except (LibraryError, ValueError, TypeError) as exc:     # never let a damaged manifest escape
        report.errors.append(f"маніфест некоректний: {exc}")
        return report
    if kind != "template" and manifest.kind != kind:
        report.errors.append(f"пакет kind={manifest.kind}, а лежить у теці {kind}")
    if (directory.parent.name, directory.name) != (manifest.id, manifest.version):
        report.errors.append(f"тека {directory.parent.name}/{directory.name} не відповідає id/version "
                             f"маніфесту {manifest.id}/{manifest.version}")

    total = 0
    for rel, entry in manifest.files.items():
        try:
            path = resolve_inside(directory, rel)
        except LibraryError as exc:
            report.errors.append(str(exc))
            continue
        if not path.is_file():
            report.errors.append(f"файла немає: {rel}")
            continue
        data = path.read_bytes()
        total += len(data)
        if len(data) != entry.size:
            report.errors.append(f"{rel}: розмір {len(data)} Б, у маніфесті {entry.size} Б")
        if sha256(data) != entry.sha256:
            report.errors.append(f"{rel}: контрольна сума не збігається (файл змінено або пошкоджено)")
        try:
            check_content(rel, data)
        except LibraryError as exc:
            report.errors.append(f"{rel}: {'; '.join(exc.problems) or exc}")
    if total > C.MAX_PACKAGE_BYTES:
        report.errors.append(f"пакет завеликий ({total} Б)")

    listed = set(manifest.files) | {name}
    for root, dirs, files in os.walk(directory, followlinks=False):
        here = Path(root)
        for d in dirs:
            if (here / d).is_symlink() or _is_junction(here / d):
                report.errors.append(f"символьне посилання в пакеті: {(here / d).relative_to(directory).as_posix()}")
        for f in files:
            rel = (here / f).relative_to(directory).as_posix()
            if (here / f).is_symlink():
                report.errors.append(f"символьне посилання в пакеті: {rel}")
            elif rel not in listed:
                report.errors.append(f"незадекларований файл: {rel}")

    if kind == "template":
        covered = {p for entry in manifest.licenses for p in entry.paths}
        for rel, entry in manifest.files.items():
            if rel.lower().endswith(LICENSED_TYPES) and entry.role in ("render", "media") and rel not in covered:
                report.errors.append(f"{rel}: немає запису про ліцензію (джерело, ліцензія)")
        if manifest.libraries:
            report.errors.append("сторонні бібліотеки шаблону (libraries) ще не погоджені: потрібна перевірка ліцензії")
        if manifest.external:
            report.errors.append("зовнішні ресурси (external) у бібліотеці не дозволені")
    report.package_hash = render_hash(raw)
    report.media_hash = media_hash(raw)
    if not report.errors:
        report.manifest = manifest
    return report
