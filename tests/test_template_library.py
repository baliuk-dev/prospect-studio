"""Demo Studio 2.0, stage 2: the template library foundation.

Every test works on a temporary store (tests/library_fixtures.py) — never on the real store,
the database, storage or public sites. Covered: discovery and registration, manifests and
required fields, versions and compatibility, checksums and the release lock, missing and
damaged resources, path traversal and path safety, several versions side by side, exact
reproduction (snapshot), the integration contracts and independence from the old Demo Studio.
"""
import ast
import json
import os
import shutil
from pathlib import Path

import pytest

from app.services.template_library import constants as C
from app.services.template_library.__main__ import main as cli, release, seal
from app.services.template_library.checksums import render_hash
from app.services.template_library.errors import (
    CompatibilityError, IntegrityError, LibraryError, NotFoundError, ResourceError, UnsafePathError)
from app.services.template_library.integration import (
    EXPORT_FOLDERS, ROUTE, export_files, export_name, library_ref, plan_resources)
from app.services.template_library.paths import check_relpath, resolve_inside
from app.services.template_library.registry import PackageKey, Registry
from app.services.template_library.resources import check_content
from app.services.template_library.serve import ResourceReader
from app.services.template_library.snapshot import TemplateRef, read_zip, ref_for, take, to_zip, verify
from app.services.template_library.validate import validate_package
from tests import library_fixtures as fx

SANDBOX = Path(__file__).resolve().parent.parent


@pytest.fixture()
def store(tmp_path):
    return fx.build_store(tmp_path / "store")


def tpl(store, version="1.0.0", template_id="test-template") -> Path:
    return store / "templates" / template_id / version


def problems_of(registry, label):
    entry = next(e for e in registry.entries.values() if e.key.label == label)
    return entry.report.errors + entry.problems


# ---------- the real store ----------

def test_real_store_is_valid_and_has_noir_cinema_clinic_pure_and_aurora_glass():
    registry = Registry()
    assert registry.problems == {}
    assert all(e.usable for e in registry.entries.values())
    # stage 4 noir-cinema, stage 5 clinic-pure, stage 6 aurora-glass, stage 8 beauty-spa
    assert sorted((t["id"], t["versions"]) for t in registry.catalog()) == [("aurora-glass", ["1.0.0", "1.1.0"]), ("beauty-spa", ["1.0.0"]), ("clinic-pure", ["1.0.0"]),
                                                                           ("noir-cinema", ["1.0.0", "1.0.1", "1.0.2"])]
    lock = json.loads((C.STORE_DIR / C.LOCK_FILE).read_text(encoding="utf-8"))
    assert sorted(lock["packages"]) == ["engine:core@1.0.0", "engine:core@1.1.0", "font:commissioner@5.3.0", "font:cormorant@5.3.0",
                                       "font:golos-text@5.3.0", "font:manrope@5.3.0", "font:montserrat@5.3.0", "font:noto-serif-display@5.3.0",
                                       "font:onest@5.3.1", "font:unbounded@5.3.0",
                                       "template:aurora-glass@1.0.0", "template:aurora-glass@1.1.0", "template:beauty-spa@1.0.0", "template:clinic-pure@1.0.0",
                                       "template:noir-cinema@1.0.0", "template:noir-cinema@1.0.1", "template:noir-cinema@1.0.2",
                                       "vendor:three@0.187.0", "vendor:three@0.187.1"]
    assert all(lock["packages"][e.key.label]["render"] == e.package_hash for e in registry.entries.values())
    for folder in ("templates", "shared/engine", "shared/vendor", "shared/fonts"):
        assert (C.STORE_DIR / folder).is_dir()


# ---------- discovery and registration ----------

def test_discovery_finds_every_package_and_version(store):
    registry = Registry(store)
    labels = {e.key.label for e in registry.entries.values()}
    assert labels == {"template:test-template@1.0.0", "template:test-template@1.1.0", "template:other-template@2.0.0",
                      "engine:core@1.0.0", "vendor:three@0.187.0", "font:test-serif@1.0.0", "font:test-sans@1.0.0"}
    assert registry.problems == {} and all(e.usable for e in registry.entries.values())
    assert [v["version"] for v in registry.versions("test-template")] == ["1.0.0", "1.1.0"]
    assert registry.latest("test-template").key.version == "1.1.0"
    catalog = registry.catalog()
    assert [(r["id"], r["version"]) for r in catalog] == [("test-template", "1.1.0")]      # drafts are not offered
    assert catalog[0]["title"] == {"uk": "Тестовий шаблон", "en": "Test template"} and catalog[0]["scene"]
    assert registry.catalog(category="hotel") == []
    assert [r["id"] for r in registry.catalog(include_drafts=True)] == ["other-template", "test-template"]


def test_a_new_package_is_registered_after_refresh(store):
    registry = Registry(store)
    fx.template(store, version="1.2.0", status="draft", marker="new")
    assert registry.versions("test-template")[-1]["version"] == "1.1.0"
    registry.refresh()
    assert registry.versions("test-template")[-1] == {"version": "1.2.0", "status": "draft", "usable": True,
                                                      "package_hash": registry.versions("test-template")[-1]["package_hash"]}
    assert registry.latest("test-template").key.version == "1.1.0"           # a draft is never "latest"


def test_drafts_and_unknown_versions(store):
    registry = Registry(store)
    with pytest.raises(NotFoundError):
        registry.get_template("other-template", "2.0.0")
    assert registry.get_template("other-template", "2.0.0", allow_draft=True).status == "draft"
    with pytest.raises(NotFoundError):
        registry.get_template("test-template", "9.9.9")
    with pytest.raises(NotFoundError):
        registry.latest("other-template")


def test_stray_files_and_badly_named_folders_are_reported(store):
    (store / "templates" / "notes.txt").write_text("x")
    (store / "templates" / "Bad_Name").mkdir()
    (store / "templates" / "test-template" / "latest").mkdir()
    registry = Registry(store)
    assert set(registry.problems) == {"template:notes.txt", "template:Bad_Name", "template:test-template/latest"}
    assert registry.get_template("test-template", "1.0.0")                  # valid packages stay usable


# ---------- manifests and required fields ----------

REQUIRED = ["format", "id", "version", "status", "title", "tagline", "description", "categories", "compat",
            "dependencies", "sections", "styles", "palettes", "default_palette", "typography", "motion", "files"]


@pytest.mark.parametrize("field", REQUIRED)
def test_every_required_field_of_a_template(store, field):
    folder = tpl(store, "1.1.0")
    if field == "files":                      # reseal() would write the files block again
        raw = json.loads((folder / C.TEMPLATE_MANIFEST).read_text(encoding="utf-8"))
        raw.pop("files")
        (folder / C.TEMPLATE_MANIFEST).write_text(json.dumps(raw), encoding="utf-8")
    else:
        fx.reseal(folder, lambda raw: raw.pop(field))
    report = validate_package(folder, "template")
    assert not report.ok and any(field in e for e in report.errors)


@pytest.mark.parametrize("mutate,expect", [
    (lambda r: r.update(unknown_field=1), "unknown_field"),
    (lambda r: r.update(format="ps-template/2"), "format"),
    (lambda r: r.update(id="Test_Template"), "id"),
    (lambda r: r.update(version="1.1"), "version"),
    (lambda r: r.update(status="published"), "status"),
    (lambda r: r["title"].pop("en"), "en"),
    (lambda r: r.update(categories=["casino"]), "categories"),
    (lambda r: r.update(default_palette="neon"), "default_palette"),
    (lambda r: r["palettes"]["ember"]["colors"].pop("line"), "7"),
    (lambda r: r["palettes"]["ember"]["colors"].update(accent="red"), "accent"),
    (lambda r: r["sections"][0].update(template="styles/main.css"), "sections/"),
    (lambda r: r["sections"][1].update(slot="hero"), "слотів"),
    (lambda r: r.update(dependencies=[d for d in r["dependencies"] if d["kind"] != "engine"]), "engine"),
    (lambda r: r["dependencies"].append({"kind": "font", "id": "test-sans", "version": "2.0.0"}), "кілька разів"),
    (lambda r: r["typography"]["heading"].update(font="missing-font"), "missing-font"),
    (lambda r: r["typography"]["body"].update(weights=[420]), "насиченість"),
    (lambda r: r["motion"].update(default_intensity="wild"), "default_intensity"),
    (lambda r: r["motion"].update(fallback="gsap"), "fallback"),
    (lambda r: r["scene"]["params"]["density"].update(default=7), "min <= default <= max"),
    (lambda r: r["scene"].update(slot="footer"), "сцена"),
    (lambda r: r.update(styles=["scripts/template.js"]), "styles/*.css"),
], ids=lambda v: v if isinstance(v, str) else "")
def test_invalid_template_manifests_are_refused(store, mutate, expect):
    folder = tpl(store, "1.1.0")
    fx.reseal(folder, mutate)
    report = validate_package(folder, "template")
    assert not report.ok
    assert any(expect in e for e in report.errors), report.errors


@pytest.mark.parametrize("content", [b"", b"{", b"[1, 2]", b'{"id": "a", "id": "b"}', "{}".encode("utf-16"),
                                     b"{" + b" " * C.MAX_MANIFEST_BYTES + b"}"],
                         ids=["empty", "broken", "array", "duplicate-keys", "utf16", "too-large"])
def test_damaged_manifest_files(store, content):
    (tpl(store) / C.TEMPLATE_MANIFEST).write_bytes(content)
    report = validate_package(tpl(store), "template")
    assert not report.ok and report.errors


def test_folder_must_match_id_and_version(store):
    shutil.copytree(tpl(store, "1.1.0"), tpl(store, "3.0.0"))
    report = validate_package(tpl(store, "3.0.0"), "template")
    assert any("не відповідає id/version" in e for e in report.errors)


def test_font_without_ukrainian_glyphs_or_hryvnia_is_refused(store):
    folder = store / "shared" / "fonts" / "test-sans" / "1.0.0"
    fx.reseal(folder, lambda r: r["font"].update(coverage="AaZz АаЯя"))      # Russian-only Cyrillic, no ₴
    report = validate_package(folder, "font")
    assert not report.ok and any("Ґ" in e and "₴" in e for e in report.errors)


@pytest.mark.parametrize("mutate,expect", [
    (lambda r: r.update(kind="engine"), "kind"),
    (lambda r: r.update(license="GPL-3.0"), "license"),
    (lambda r: r.update(license_file="files/test-sans-latin.woff2"), "license_file"),
    (lambda r: r.pop("font"), "font"),
    (lambda r: r.update(entry=["files/missing.js"]), "entry"),
])
def test_invalid_shared_manifests_are_refused(store, mutate, expect):
    folder = store / "shared" / "fonts" / "test-sans" / "1.0.0"
    fx.reseal(folder, mutate)
    report = validate_package(folder, "font")
    assert not report.ok and any(expect in e for e in report.errors), report.errors


# ---------- versions and compatibility ----------

def test_template_needs_a_supported_library_format_and_spec(store):
    fx.reseal(tpl(store, "1.1.0"), lambda r: r["compat"].update(spec=1))
    assert any("spec" in e for e in validate_package(tpl(store, "1.1.0"), "template").errors)
    fx.reseal(tpl(store, "1.1.0"), lambda r: r["compat"].update(spec=2, library_format=2))
    assert any("library_format" in e for e in validate_package(tpl(store, "1.1.0"), "template").errors)


def test_missing_or_unusable_dependency_makes_the_template_unusable(store):
    shutil.rmtree(store / "shared" / "fonts" / "test-serif")
    registry = Registry(store)
    assert any("test-serif" in p for p in problems_of(registry, "template:test-template@1.0.0"))
    with pytest.raises(CompatibilityError):
        registry.get_template("test-template", "1.0.0")
    assert "font:test-serif@1.0.0" in registry.problems                      # the lock remembers it


def test_only_the_approved_three_version_is_accepted(store):
    old = store / "shared" / "vendor" / "three" / "0.160.0"
    shutil.copytree(store / "shared" / "vendor" / "three" / "0.187.0", old)
    fx.reseal(old, lambda r: r.update(version="0.160.0", upstream_version="0.160.0", status="draft"))
    registry = Registry(store)
    assert any("0.160.0 не погоджено" in p for p in problems_of(registry, "vendor:three@0.160.0"))
    assert registry.get_template("test-template", "1.1.0")                   # pinned to 0.187.0: unaffected


def test_released_template_cannot_depend_on_a_draft(store):
    folder = store / "shared" / "fonts" / "test-sans" / "1.1.0"
    shutil.copytree(store / "shared" / "fonts" / "test-sans" / "1.0.0", folder)
    fx.reseal(folder, lambda r: r.update(version="1.1.0", status="draft"))
    fx.template(store, version="1.3.0", status="draft", marker="d")
    fx.reseal(tpl(store, "1.3.0"), lambda r: (r.update(status="released"), r["dependencies"][2].update(version="1.1.0")))
    registry = Registry(store)
    assert any("чернетки" in p for p in problems_of(registry, "template:test-template@1.3.0"))


def test_a_scene_needs_three_somewhere_in_the_dependencies(store):
    engine = store / "shared" / "engine" / "core" / "1.0.0"
    fx.reseal(engine, lambda r: r.update(requires=[]))
    registry = Registry(store)
    assert any("three" in p for p in problems_of(registry, "template:test-template@1.0.0"))


def test_deprecated_versions_stay_reproducible_but_are_not_offered(store):
    registry = Registry(store)
    ref = ref_for(registry.get_template("test-template", "1.0.0"))
    shutil.copytree(tpl(store, "1.1.0"), tpl(store, "1.4.0"))
    fx.reseal(tpl(store, "1.4.0"), lambda r: r.update(version="1.4.0", status="deprecated"))
    release(Registry(store))
    registry = Registry(store)
    assert registry.latest("test-template").key.version == "1.1.0"
    assert registry.get_template("test-template", "1.4.0").status == "deprecated"
    assert verify(registry, ref)


# ---------- checksums and the release lock ----------

def test_a_changed_byte_is_detected_everywhere(store):
    registry = Registry(store)
    ref = ref_for(registry.get_template("test-template", "1.0.0"))
    css = tpl(store) / "styles" / "main.css"
    css.write_bytes(css.read_bytes().replace(b"60vh", b"61vh"))               # same size, other bytes
    registry.refresh()
    assert any("контрольна сума" in e for e in problems_of(registry, "template:test-template@1.0.0"))
    with pytest.raises(IntegrityError):
        registry.get_template("test-template", "1.0.0")
    with pytest.raises(IntegrityError):
        take(registry, ref)
    with pytest.raises(IntegrityError):
        ResourceReader(registry).read("template", "test-template", "1.0.0", "styles/main.css")


def test_resealing_a_released_version_is_caught_by_the_lock(store):
    """Even with a consistent manifest, a released version may not change: only a new version may."""
    folder = tpl(store)
    (folder / "styles" / "main.css").write_text(".t-hero{color:red}")
    fx.reseal(folder)
    registry = Registry(store)
    assert any("library.lock.json" in p for p in problems_of(registry, "template:test-template@1.0.0"))
    with pytest.raises(IntegrityError):
        registry.get_template("test-template", "1.0.0")
    with pytest.raises(SystemExit):
        release(registry)                                                     # the lock refuses the change


def test_released_but_not_locked_and_locked_but_missing(store):
    lock = json.loads((store / C.LOCK_FILE).read_text())
    del lock["packages"]["template:test-template@1.1.0"]
    lock["packages"]["template:ghost@1.0.0"] = {"render": "0" * 64, "media": "0" * 64}
    (store / C.LOCK_FILE).write_text(json.dumps(lock))
    registry = Registry(store)
    assert any("не зафіксовано" in p for p in problems_of(registry, "template:test-template@1.1.0"))
    assert "template:ghost@1.0.0" in registry.problems
    (store / C.LOCK_FILE).write_text("{broken")
    assert "lock" in Registry(store).problems


def test_previews_may_be_reshot_without_changing_the_version(store):
    registry = Registry(store)
    ref = ref_for(registry.get_template("test-template", "1.0.0"))
    before = take(registry, ref).snapshot_hash
    (tpl(store) / "previews" / "cover.png").write_bytes(fx.png(20, 10))
    fx.reseal(tpl(store))
    registry.refresh()
    entry = registry.get_template("test-template", "1.0.0")
    assert entry.package_hash == ref.package_hash and entry.report.warnings      # render unchanged, noted
    assert take(registry, ref).snapshot_hash == before


def test_seal_refuses_released_packages(store):
    with pytest.raises(SystemExit):
        seal(tpl(store))
    fx.template(store, "fresh", "0.1.0", status="draft")
    (tpl(store, "0.1.0", "fresh") / "styles" / "main.css").write_text(".x{}")
    assert seal(tpl(store, "0.1.0", "fresh"))["files"]["styles/main.css"]["size"] == 4


# ---------- missing and damaged resources ----------

@pytest.mark.parametrize("rel,data,expect", [
    ("images/poster.png", b"not a png", "сигнатура"),
    ("styles/main.css", b"\xff\xfe\x00bad", "UTF-8"),
    ("styles/main.css", b"@import url(theme.css);", "@import"),
    ("styles/main.css", b".a{background:url(https://cdn.example.com/x.png)}", "зовнішнє посилання"),
    ("styles/main.css", b".a{background:url(//cdn.example.com/x.png)}", "без протоколу"),
    ("sections/hero.html", b'<script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script>', "зовнішнє"),
    ("sections/hero.html", b'<a href="javascript:alert(1)">x</a>', "javascript"),
    ("sections/hero.html", b'<iframe src="x.html"></iframe>', "iframe"),
    ("scripts/template.js", b"fetch('/api/demo-studio/demos')", "fetch"),
    ("scripts/template.js", b"eval('1')", "eval"),
    ("scripts/template.js", b"import('./x.js')", "import()"),
    ("scripts/template.js", b"new WebSocket('ws://x')", "WebSocket"),
])
def test_damaged_or_unsafe_resources(store, rel, data, expect):
    folder = tpl(store, "1.1.0")
    (folder / rel).write_bytes(data)
    fx.reseal(folder)
    report = validate_package(folder, "template")
    assert not report.ok and any(expect in e for e in report.errors), report.errors


def test_svg_with_script_is_refused_and_clean_svg_needs_a_licence(store):
    with pytest.raises(ResourceError):
        check_content("images/x.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
    with pytest.raises(ResourceError):
        check_content("images/x.svg", b'<svg xmlns="http://www.w3.org/2000/svg" onload="x()"></svg>')
    folder = tpl(store, "1.1.0")
    (folder / "images" / "ok.svg").write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="2"/></svg>')
    fx.reseal(folder)
    assert any("ok.svg" in e and "ліцензі" in e for e in validate_package(folder, "template").errors)


def test_missing_file_unlisted_file_and_forbidden_types(store):
    folder = tpl(store, "1.1.0")
    (folder / "scripts" / "template.js").unlink()
    (folder / "images" / "extra.png").write_bytes(fx.png())
    (folder / ".env").write_text("SECRET=1")
    errors = validate_package(folder, "template").errors
    assert any("файла немає: scripts/template.js" in e for e in errors)
    assert any("незадекларований файл: images/extra.png" in e for e in errors)
    assert any("незадекларований файл: .env" in e for e in errors)
    for name in ("x.exe", "x.php", "x.html.bak", "x"):
        with pytest.raises(ResourceError):
            check_content(f"scripts/{name}", b"data")


def test_file_in_an_unknown_folder_or_wrong_role(store):
    folder = tpl(store, "1.1.0")
    (folder / "misc").mkdir()
    (folder / "misc" / "a.css").write_text(".a{}")
    fx.reseal(folder)
    assert any("misc/a.css" in e for e in validate_package(folder, "template").errors)


def test_oversized_file_is_refused():
    with pytest.raises(ResourceError):
        check_content("images/big.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * (C.MAX_FILE_BYTES + 1))


def test_three_namespace_strings_are_not_external_resources():
    check_content("files/three.js", b'var ns = "http://www.w3.org/1999/xhtml"; var svg = "http://www.w3.org/2000/svg";')


# ---------- path traversal and path safety ----------

@pytest.mark.parametrize("rel", [
    "../secret.txt", "styles/../../x.css", "/etc/passwd", "C:/Windows/win.ini", "styles\\main.css", "styles//x.css",
    "./styles/x.css", "styles/.hidden.css", "", "con.txt", "styles/NUL.css", "styles/x.css.", "a/b/c/d/e/f/g.css",
    "styles/x y.css", "styles/%2e%2e.css", "styles/x\x00.css", "x" * 301,
])
def test_unsafe_paths_are_refused(rel):
    with pytest.raises(UnsafePathError):
        check_relpath(rel)


@pytest.mark.parametrize("key", ["../../../outside.css", "styles/../../template.json", "C:/x.css", "styles\\x.css"])
def test_manifest_cannot_point_outside_the_package(store, key):
    folder = tpl(store, "1.1.0")
    raw = json.loads((folder / C.TEMPLATE_MANIFEST).read_text())
    raw["files"][key] = {"sha256": "0" * 64, "size": 1, "role": "render"}
    (folder / C.TEMPLATE_MANIFEST).write_text(json.dumps(raw))
    assert not validate_package(folder, "template").ok


@pytest.mark.parametrize("args", [
    ("template", "../templates", "1.0.0", "styles/main.css"), ("template", "test-template", "../1.0.0", "styles/main.css"),
    ("template", "test-template", "1.0.0", "../../../library.lock.json"), ("template", "test-template", "1.0.0", "template.json"),
    ("template", "test-template", "1.0.0", "previews/../template.json"), ("secrets", "test-template", "1.0.0", "x.css"),
])
def test_reader_refuses_traversal_and_unlisted_files(store, args):
    with pytest.raises(LibraryError):
        ResourceReader(Registry(store)).read(*args)


def test_links_inside_a_package_are_refused(store, tmp_path):
    outside = tmp_path / "outside.css"
    outside.write_text(".x{}")
    link = tpl(store, "1.1.0") / "styles" / "linked.css"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("creating symbolic links is not permitted on this machine")
    assert any("посилання" in e for e in validate_package(tpl(store, "1.1.0"), "template").errors)
    with pytest.raises(UnsafePathError):
        resolve_inside(tpl(store, "1.1.0"), "styles/linked.css")


# ---------- several versions side by side ----------

def test_versions_live_side_by_side_and_do_not_affect_each_other(store):
    registry = Registry(store)
    old, new = (ref_for(registry.get_template("test-template", v)) for v in ("1.0.0", "1.1.0"))
    assert old.package_hash != new.package_hash
    snap_old, snap_new = take(registry, old), take(registry, new)
    assert snap_old.files["template/styles/main.css"] != snap_new.files["template/styles/main.css"]
    assert snap_old.packages[1:] == snap_new.packages[1:]                    # same pinned engine, vendor, fonts
    (tpl(store, "1.1.0") / "styles" / "main.css").write_text("damaged")
    registry.refresh()
    assert take(registry, old).snapshot_hash == snap_old.snapshot_hash      # 1.0.0 still exact
    with pytest.raises(IntegrityError):
        take(registry, new)


def test_two_versions_of_a_shared_package_coexist(store):
    folder = store / "shared" / "engine" / "core" / "2.0.0"
    shutil.copytree(store / "shared" / "engine" / "core" / "1.0.0", folder)
    (folder / "files" / "motion.js").write_text('(function () { window.PSMotion = { v: 2 }; })();\n')
    fx.reseal(folder, lambda r: r.update(version="2.0.0"))
    release(Registry(store))
    registry = Registry(store)
    assert registry.get("engine", "core", "2.0.0") and registry.get("engine", "core", "1.0.0")
    snap = take(registry, ref_for(registry.get_template("test-template", "1.0.0")))
    assert ("engine:core@1.0.0", registry.get("engine", "core", "1.0.0").package_hash) in snap.packages


# ---------- exact reproduction ----------

def test_snapshot_is_exact_and_deterministic(store):
    registry = Registry(store)
    ref = ref_for(registry.get_template("test-template", "1.0.0"))
    first, second = take(registry, ref), take(Registry(store), ref)
    assert first.snapshot_hash == second.snapshot_hash and first.files == second.files
    assert to_zip(first) == to_zip(second)
    labels = [label for label, _ in first.packages]
    # template first, then its dependencies, each after what it needs (vendor before engine)
    assert labels == ["template:test-template@1.0.0", "vendor:three@0.187.0", "engine:core@1.0.0",
                      "font:test-sans@1.0.0", "font:test-serif@1.0.0"]
    assert "template/previews/cover.png" not in first.files                 # media is not part of a site
    assert first.files["template/styles/main.css"] == (tpl(store) / "styles" / "main.css").read_bytes()


def test_snapshot_archive_reproduces_the_same_snapshot(store, tmp_path):
    registry = Registry(store)
    snap = take(registry, ref_for(registry.get_template("test-template", "1.1.0")))
    archive = to_zip(snap)
    again = read_zip(archive)
    assert again.snapshot_hash == snap.snapshot_hash and again.files == snap.files and again.ref == snap.ref
    # the archive is independent of the store: delete the store, the archive still reproduces it
    shutil.rmtree(store)
    assert read_zip(archive).snapshot_hash == snap.snapshot_hash


def test_damaged_snapshot_archive_is_refused(store):
    import io
    import zipfile
    registry = Registry(store)
    archive = to_zip(take(registry, ref_for(registry.get_template("test-template", "1.1.0"))))
    source = zipfile.ZipFile(io.BytesIO(archive))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            target.writestr(name, b".t-hero{color:red}" if name == "template/styles/main.css" else data)
    with pytest.raises(IntegrityError):
        read_zip(out.getvalue())
    with pytest.raises(IntegrityError):
        read_zip(b"not a zip")


def test_a_pin_with_another_hash_is_refused(store):
    registry = Registry(store)
    entry = registry.get_template("test-template", "1.0.0")
    with pytest.raises(IntegrityError):
        take(registry, TemplateRef("test-template", "1.0.0", "f" * 64))
    ref = TemplateRef.from_dict(ref_for(entry).to_dict())
    assert ref == ref_for(entry)
    for bad in ({"template": "../x", "version": "1.0.0", "package_hash": "0" * 64},
                {"template": "x-y", "version": "1", "package_hash": "0" * 64},
                {"template": "x-y", "version": "1.0.0", "package_hash": "XYZ"},
                {"template": "x-y", "version": "1.0.0"}):
        with pytest.raises(LibraryError):
            TemplateRef.from_dict(bad)


def test_package_hash_ignores_formatting_but_not_content(store):
    raw = json.loads((tpl(store) / C.TEMPLATE_MANIFEST).read_text())
    assert render_hash(raw) == render_hash(json.loads(json.dumps(raw, indent=4, sort_keys=False)))
    changed = json.loads(json.dumps(raw))
    changed["palettes"]["ember"]["colors"]["accent"] = "#e0a459"
    assert render_hash(changed) != render_hash(raw)


def test_cli_status_and_snapshot(store, tmp_path, capsys):
    assert cli(["--root", str(store), "status"]) == 0
    out = tmp_path / "snap.zip"
    assert cli(["--root", str(store), "snapshot", "test-template", "1.0.0", str(out)]) == 0
    assert read_zip(out.read_bytes()).ref.version == "1.0.0"


# ---------- serving one file (future route) ----------

def test_reader_serves_listed_files_with_safe_headers(store):
    reader = ResourceReader(Registry(store))
    font = reader.read("font", "test-sans", "1.0.0", "files/test-sans-cyrillic.woff2")
    assert font.mime == "font/woff2"
    assert font.headers["X-Content-Type-Options"] == "nosniff" and font.headers["Access-Control-Allow-Origin"] == "*"
    assert font.headers["Cross-Origin-Resource-Policy"] == "cross-origin" and "immutable" in font.headers["Cache-Control"]
    assert "sandbox" in font.headers["Content-Security-Policy"]
    assert reader.read("template", "test-template", "1.0.0", "styles/main.css").mime.startswith("text/css")
    draft = reader.read("template", "other-template", "2.0.0", "styles/main.css", allow_draft=True)
    assert draft.headers["Cache-Control"] == "no-store"
    with pytest.raises(NotFoundError):
        reader.read("template", "other-template", "2.0.0", "styles/main.css")      # drafts only on request


# ---------- integration contracts ----------

def test_dispatch_rule_old_demos_stay_on_the_old_renderer(store):
    assert library_ref({"schema_version": 1, "design_system": "apple_glass"}) is None
    assert library_ref({"design_system": "apple_glass"}) is None                   # stored v1 specs
    assert library_ref(None) is None
    registry = Registry(store)
    ref = ref_for(registry.get_template("test-template", "1.0.0"))
    assert library_ref({"schema_version": 2, "library": ref.to_dict()}) == ref
    with pytest.raises(LibraryError):
        library_ref({"schema_version": 3})
    with pytest.raises(LibraryError):
        library_ref({"schema_version": 2})


def test_resource_plan_per_mode(store):
    registry = Registry(store)
    snap = take(registry, ref_for(registry.get_template("test-template", "1.0.0")))
    origin = "http://127.0.0.1:8000"
    plan = plan_resources(snap, "preview", origin=origin)
    assert plan.styles[0] == f"{origin}{ROUTE}/engine/core/1.0.0/files/engine.css"
    assert plan.styles[-2:] == [f"{origin}{ROUTE}/template/test-template/1.0.0/styles/main.css",
                                f"{origin}{ROUTE}/template/test-template/1.0.0/animations/reveal.css"]
    assert plan.scripts[0].endswith("/engine/core/1.0.0/files/motion.js")
    assert plan.lazy == [f"{origin}{ROUTE}/vendor/three/0.187.0/files/three-test.js"]     # 3D only on demand
    assert len(plan.fonts) == 6 and all(u.endswith(".woff2") for u in plan.fonts)
    assert plan.csp["script-src"] == [f"{origin}{ROUTE}/"] and plan.csp["font-src"] == [f"{origin}{ROUTE}/"]
    degraded = plan_resources(snap, "public", origin=None)
    assert degraded.degraded and not (degraded.styles or degraded.scripts or degraded.fonts or degraded.csp)
    export = plan_resources(snap, "export", origin=origin)
    assert all(not u.startswith(("http", "/")) for u in export.styles + export.scripts + export.lazy + export.fonts)
    with pytest.raises(LibraryError):
        plan_resources(snap, "print", origin=origin)


def test_export_files_fit_the_public_server_rules(store):
    import re
    registry = Registry(store)
    snap = take(registry, ref_for(registry.get_template("test-template", "1.0.0")))
    files = export_files(snap)
    assert files == export_files(snap)                                         # deterministic
    names = [f.path for f in files]
    assert len(names) == len(set(names))
    from app.public_server.layout import FILE_RE as rule          # the public server's own rule
    assert all(rule.match(n) for n in names), names
    assert "assets/fonts/test-sans-1.0.0-files-test-sans-cyrillic.woff2" in names
    assert not any("sections" in n or n.endswith((".html", ".json")) for n in names)
    assert {f.mime for f in files if f.path.endswith(".woff2")} == {"font/woff2"}
    assert export_name("template/models/a.glb").startswith("assets/models/") and EXPORT_FOLDERS[".glb"] == "models"


# ---------- independence from the old Demo Studio ----------

def _imports(package_dir: Path) -> set:
    found = set()
    for path in package_dir.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)
            elif isinstance(node, ast.Import):
                found.update(a.name for a in node.names)
    return found


def _top_level_imports(package_dir: Path) -> set:
    """Imports executed when a module is loaded (not the lazy ones inside functions)."""
    found = set()
    for path in package_dir.rglob("*.py"):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)
            elif isinstance(node, ast.Import):
                found.update(a.name for a in node.names)
    return found


def test_library_and_old_demo_studio_do_not_import_each_other():
    """Stage 3 rule: the library knows nothing of the app; the old Demo Studio loads only the
    tiny dispatch module and reaches the bridge (demo_studio2) lazily, inside format-2 branches;
    it never reaches the library directly."""
    library = SANDBOX / "app" / "services" / "template_library"
    old = SANDBOX / "app" / "services" / "demo_studio"
    assert not {m for m in _imports(library) if m.startswith("app.") and not m.startswith("app.services.template_library")}
    assert not {m for m in _imports(old) if "template_library" in m}
    assert {m for m in _top_level_imports(old) if "demo_studio2" in m} <= {"app.services.demo_studio2.dispatch"}
    assert not [p for p in (SANDBOX / "app" / "services" / "demo_studio2" / "dispatch.py").read_text(encoding="utf-8").splitlines()
                if p.startswith(("import ", "from "))]                      # dispatch imports nothing
    api = SANDBOX / "app" / "api" / "routes"
    users = {p.name for p in api.glob("*.py") if "template_library" in p.read_text(encoding="utf-8")}
    assert users <= {"demo_library.py", "demo_studio.py"}
    assert not {m for m in _top_level_imports(api) if "template_library" in m} - {
        "app.services.template_library.errors", "app.services.template_library.snapshot"}


def test_library_store_is_outside_the_old_renderer_and_does_not_change_it():
    from app.services.demo_studio import renderer
    from tests import demo_v1_cases as v1
    assert renderer.SITE_DIR not in C.STORE_DIR.parents and C.STORE_DIR not in renderer.SITE_DIR.parents
    before = v1.resources()
    Registry()                                                                # scanning the library
    assert v1.resources() == before
    assert [str(p) for p in renderer.environment().loader.searchpath] == [str(renderer.TEMPLATES_DIR)]
    spec = v1.build_case("rich:premium_dark:1")
    manifest = json.loads((v1.GOLDEN / "manifest.json").read_text(encoding="utf-8"))
    assert v1.summary(v1.render(spec, "public"))["html"] == manifest["renders"]["rich:premium_dark:1#public"]["html"]


def test_tests_never_write_into_real_public_sites(env):
    """conftest.env: PUBLIC_SITE_DIR of a .env can never send test publications to real sites."""
    from app.core.config import get_settings
    settings = get_settings()
    assert env in settings.effective_public_site_dir.parents
    assert settings.effective_public_site_dir == settings.storage_dir / "public_site"


def test_registry_key_labels():
    assert PackageKey("font", "test-sans", "1.0.0").label == "font:test-sans@1.0.0"
