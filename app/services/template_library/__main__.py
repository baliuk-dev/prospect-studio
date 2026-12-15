"""Command line of the template library (run from the project root):

    python -m app.services.template_library status          every package, its state and problems
    python -m app.services.template_library seal <dir>      (re)write "files" of a DRAFT package
    python -m app.services.template_library release         record released packages in the lock
    python -m app.services.template_library snapshot <id> <version> <out.zip>

`seal` never touches a released package; `release` only ADDS lock entries and refuses to
change an existing one (a released version is immutable: publish a new version instead).
"""
import argparse
import json
import sys
from pathlib import Path

from app.services.template_library import constants as C
from app.services.template_library.checksums import sha256
from app.services.template_library.paths import check_relpath
from app.services.template_library.registry import Registry, read_lock
from app.services.template_library.snapshot import TemplateRef, take, to_zip
from app.services.template_library.validate import read_manifest

ROLES = {**C.TEMPLATE_FOLDERS, **C.SHARED_FOLDERS}


def seal(directory: Path) -> dict:
    """Recompute the files block of a draft package from its folder (authoring helper)."""
    name = C.TEMPLATE_MANIFEST if (directory / C.TEMPLATE_MANIFEST).exists() else C.SHARED_MANIFEST
    raw = read_manifest(directory / name)
    if raw.get("status") != "draft":
        raise SystemExit("seal: лише для чернеток (status=draft); випущену версію змінювати не можна")
    files = {}
    for path in sorted(p for p in directory.rglob("*") if p.is_file() and p.name != name):
        rel = check_relpath(path.relative_to(directory).as_posix())
        data = path.read_bytes()
        files[rel] = {"sha256": sha256(data), "size": len(data), "role": ROLES.get(rel.split("/")[0], "render")}
    raw["files"] = files
    (directory / name).write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return raw


def release(registry: Registry) -> list[str]:
    lock = read_lock(registry.root)
    added = []
    for entry in registry.entries.values():
        if entry.status not in ("released", "deprecated") or not entry.report.ok:
            continue
        label = entry.key.label
        record = {"render": entry.package_hash, "media": entry.report.media_hash}
        old = lock["packages"].get(label)
        if old is None:
            lock["packages"][label] = record
            added.append(label)
        elif old["render"] != record["render"]:
            raise SystemExit(f"release: {label} уже випущено з іншим вмістом — створіть нову версію")
    (registry.root / C.LOCK_FILE).write_text(json.dumps(lock, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                             encoding="utf-8")
    return added


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="template_library")
    parser.add_argument("--root", type=Path, default=C.STORE_DIR)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    p_seal = sub.add_parser("seal")
    p_seal.add_argument("directory", type=Path)
    sub.add_parser("release")
    p_snap = sub.add_parser("snapshot")
    p_snap.add_argument("template")
    p_snap.add_argument("version")
    p_snap.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    if args.command == "seal":
        raw = seal(args.directory)
        print(f"sealed {len(raw['files'])} files")
        return 0
    registry = Registry(args.root)
    if args.command == "status":
        print(json.dumps(registry.summary(), ensure_ascii=False, indent=1))
        return 0 if not registry.problems and all(e.usable for e in registry.entries.values()) else 1
    if args.command == "release":
        print("added:", release(registry) or "nothing")
        return 0
    entry = registry.get_template(args.template, args.version, allow_draft=True)
    args.output.write_bytes(to_zip(take(registry, TemplateRef(entry.key.id, entry.key.version, entry.package_hash),
                                        allow_draft=True)))
    print(f"snapshot -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
