"""Demo Studio 2.0, stage 5: clinic-pure 1.0.0 — the second real template of the library — and the
font packages it adds (Onest 5.3.1, Golos Text 5.3.0), read from the app's REAL store (released
and locked). It reuses engine core 1.0.0 and has no 3D scene.

Covered: the store and its lock, licences and sources, fonts (Ukrainian coverage, faces), the
contrast of every palette (also on the inverted bands), every field the editor offers is on the
page (and inline editable), placeholders only in the editor (with this template's own hints),
every switch and template setting changes the page, exact reproduction (golden HTML of all four
modes), the ZIP / publication files without Three.js, the public server, the library route and
the page CSP; a business without contacts renders on /p/ (also noir-cinema: the `first` filter).
Browser checks (fonts, motion, menus, tabs, carousels, mobile, file://): _tools/clinic_browser.mjs.
Regenerate the golden pages only on purpose: python -B -m tests.test_clinic_pure --write
"""
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from markupsafe import escape

from app.core.config import get_settings
from app.public_server.config import PublicConfig
from app.public_server.layout import FILE_RE, read_manifest
from app.public_server.server import CSP as PUBLIC_CSP, create_app as create_public_app
from app.services.demo_studio import renderer as v1
from app.services.demo_studio.renderer import AssetRef
from app.services.demo_studio.sections import SECTION_TYPES
from app.services.demo_studio2 import library, render2
from app.services.demo_studio2.spec2 import check_against, load
from app.services.template_library import constants as C
from app.services.template_library.checksums import render_hash
from app.services.template_library.registry import Registry
from app.services.template_library.snapshot import TemplateRef, take
from tests import clinic_data
from tests.demo_data import create_business, detail, save, upload

API = "/api/demo-studio"
GOLDEN = Path(__file__).parent / "golden" / "clinic"
TOOLS = Path(__file__).resolve().parents[1] / "scripts" / "library"
NOW = datetime(2026, 11, 9, tzinfo=timezone.utc)
ORIGIN = "http://testserver"
ASSETS = {i: AssetRef(url=f"{ORIGIN}/api/demo-studio/assets/{i}/file", width=1200, height=900) for i in clinic_data.ASSET_IDS}
# Shown on the page but not inline-editable in the preview (edited in the section form): gallery alt texts are attributes.
NOT_INLINE = {("gallery", "alt")}
NOIR_HASH_STAGE4 = "47f617afa3cf"                          # noir-cinema 1.0.0 as released at stage 4


@pytest.fixture(scope="module")
def registry():
    return Registry()                       # the app's real store


@pytest.fixture(scope="module")
def snap(registry):
    entry = registry.get_template("clinic-pure", "1.0.0")
    return take(registry, TemplateRef("clinic-pure", "1.0.0", entry.package_hash))


def rich(snap, **over):
    spec = load(clinic_data.spec(snap.ref.to_dict(), **over))
    check_against(spec, snap.manifest())
    return spec


def page(snap, spec=None, mode="public", **kw):
    return render2.render(snap, spec or rich(snap), mode=mode, assets=ASSETS, origin=ORIGIN, now=NOW, **kw)


def shared_manifest(kind, pid, version):
    folder = C.STORE_DIR / "shared" / C.SHARED_DIRS[kind] / pid / version
    return folder, json.loads((folder / C.SHARED_MANIFEST).read_text(encoding="utf-8"))


def npm_integrity(name):
    lock = json.loads((TOOLS / "package-lock.json").read_text(encoding="utf-8"))
    return lock["packages"][f"node_modules/{name}"]


# ---------- the store ----------

def test_store_has_clinic_pure_and_its_packages_released_and_locked(registry):
    assert registry.problems == {}
    labels = {e.key.label for e in registry.entries.values()}
    assert {"template:clinic-pure@1.0.0", "font:onest@5.3.1", "font:golos-text@5.3.0", "engine:core@1.0.0"} <= labels
    assert all(e.usable and e.status == "released" for e in registry.entries.values())
    lock = json.loads((C.STORE_DIR / C.LOCK_FILE).read_text(encoding="utf-8"))["packages"]
    assert {label: rec["render"] for label, rec in lock.items()} == {e.key.label: e.package_hash for e in registry.entries.values()}
    assert lock["template:noir-cinema@1.0.0"]["render"].startswith(NOIR_HASH_STAGE4)          # noir untouched
    assert "template:aurora-glass@1.0.0" in labels                                              # stage 6


def test_template_manifest(snap):
    m = snap.manifest()
    assert m["categories"] == ["medical_center", "dentistry"]
    assert list(m["palettes"]) == ["pure", "mint", "pearl", "nocturne"] and m["default_palette"] == "pure"
    assert [d["id"] for d in m["dependencies"]] == ["core", "onest", "golos-text"]
    assert [s["slot"] for s in m["sections"]] == ["hero", "care", "services", "doctors", "technology", "journey",
                                                  "consult", "reviews", "faq", "appointment", "contacts"]
    assert [s["slot"] for s in m["optional_sections"]] == ["about", "interior", "route"]
    assert {s["slot"] for s in m["sections"] if s.get("required")} == {"hero", "appointment", "contacts"}
    assert all(s["title"]["uk"] and s["title"]["en"] for s in m["sections"][1:] + m["optional_sections"])
    assert "scene" not in m and not m.get("external") and not m.get("libraries")              # no 3D, no CDN, no GSAP
    assert not any(f.startswith(("images/", "models/", "previews/")) for f in m["files"])      # no pictures at all


def test_licences_and_sources_are_recorded(snap):
    m = snap.manifest()
    files = set(m["files"])
    covered = {p for entry in m["licenses"] for p in entry["paths"]}
    assert files - covered == {"licenses/NOTICE.txt"} and {e["license"] for e in m["licenses"]} == {"own"}
    notice = snap.files["template/licenses/NOTICE.txt"].decode("utf-8")
    assert "жодних фотографій" in notice and "Onest" in notice and "Golos Text" in notice
    for font, version in (("onest", "5.3.1"), ("golos-text", "5.3.0")):
        _, raw = shared_manifest("font", font, version)
        dep = npm_integrity(f"@fontsource-variable/{font}")
        assert raw["license"] == "OFL-1.1" and dep["integrity"] in raw["source"] and dep["version"] == version


@pytest.mark.parametrize("font,version,family", [("onest", "5.3.1", "Onest Variable"), ("golos-text", "5.3.0", "Golos Text Variable")])
def test_fonts_cover_ukrainian_and_declare_every_face(font, version, family):
    folder, raw = shared_manifest("font", font, version)
    info = raw["font"]
    assert info["family"] == family and all(ch in info["coverage"] for ch in C.REQUIRED_GLYPHS + "ʼ’«»—№")
    assert "cmap" in info["verified_by"]                                     # the font's own table, not the CSS
    woff = sorted(f for f in raw["files"] if f.endswith(".woff2"))
    assert sorted(face["file"] for face in info["faces"]) == woff and len(woff) == 3
    for face in info["faces"]:
        assert (folder / face["file"]).read_bytes()[:4] == b"wOF2" and face["style"] == "normal"
        if "-cyrillic-wght" in face["file"]:
            assert "U+0490-0491" in face["unicode_range"]                    # Ґ ґ
        if "-cyrillic-ext-" in face["file"]:
            assert "U+20B4" in face["unicode_range"]                         # ₴
    assert "SIL OPEN FONT LICENSE" in (folder / "licenses" / "OFL.txt").read_text(encoding="utf-8").upper()


def test_the_older_font_packages_keep_their_hashes(registry):
    """Rebuilding the pipeline for stage 5 left the stage-4 packages byte-identical (the lock is authoritative)."""
    lock = json.loads((C.STORE_DIR / C.LOCK_FILE).read_text(encoding="utf-8"))["packages"]
    for kind, pid, version in (("font", "cormorant", "5.3.0"), ("font", "commissioner", "5.3.0"), ("vendor", "three", "0.187.0"),
                               ("engine", "core", "1.0.0")):
        _, raw = shared_manifest(kind, pid, version)
        assert render_hash(raw) == lock[f"{kind}:{pid}@{version}"]["render"]
    assert "2026-11-09" in shared_manifest("font", "cormorant", "5.3.0")[1]["font"]["verified_by"]   # the date of its first check


# ---------- palettes: readable everywhere ----------

def _mix(a: str, b: str, share: float) -> str:
    """CSS color-mix(in srgb, a share, b): a straight mix of the sRGB channels."""
    pa, pb = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(pa, pb))


@pytest.mark.parametrize("key", ["pure", "mint", "pearl", "nocturne"])
def test_every_palette_has_readable_text(snap, key):
    c = snap.manifest()["palettes"][key]["colors"]
    on_accent = "#0b0b0b" if v1._contrast(c["accent"], "#0b0b0b") >= v1._contrast(c["accent"], "#ffffff") else "#ffffff"
    pairs = {"text/bg": (c["text"], c["background"]), "muted/bg": (c["muted"], c["background"]),
             "muted/surface": (c["muted"], c["surface"]), "accent/bg": (c["accent"], c["background"]),
             "button": (on_accent, c["accent"]),
             # the inverted bands (technology, consultation): background = text colour
             "band text": (c["background"], c["text"]), "band muted": (_mix(c["background"], c["text"], .64), c["text"]),
             "band accent_2": (c["accent_2"], c["text"])}
    low = {name: round(v1._contrast(*pair), 2) for name, pair in pairs.items() if v1._contrast(*pair) < 4.5}
    assert low == {}, f"{key}: contrast below 4.5:1 {low}"


# ---------- every field on the page ----------

def _texts(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in ("kind", "target", "icon"):
                yield from _texts(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _texts(v, path + (i,))
    elif isinstance(node, str) and node:
        yield path, node


def test_every_filled_field_is_on_the_client_page(snap):
    html = page(snap).html
    for section in clinic_data.SECTIONS:
        for path, value in _texts(section["content"]):
            for line in filter(None, (x.strip() for x in value.split("\n"))):
                assert str(escape(line)) in html, (section["slot"], path, line)
    for asset in ASSETS.values():
        assert asset.url in html                                             # all 14 photos
    for value in ("+380322345678", "+380671234500", "care@yasen.example", "https://instagram.com/yasen.example",
                  "08:00–20:00", "вихідний", "За даними Google", "49.833700,23.999700", "49.8337° N"):
        assert value in html, value
    assert html.count('href="#appointment"') >= 6                            # header, hero card + button, areas, doctors, footer, call bar


def test_every_text_field_is_inline_editable_in_the_editor(snap):
    html = page(snap, mode="editable").html
    edits = set(re.findall(r'data-ps-edit="([^"]+)"', html))
    images = set(re.findall(r'data-ps-img="([^"]+)"', html))
    for section in clinic_data.SECTIONS:
        fields = {f.key: f for f in SECTION_TYPES[section["type"]].fields}
        for key, value in section["content"].items():
            f = fields[key]
            if f.kind in ("text", "textarea") and value and (section["type"], key) not in NOT_INLINE:
                assert f"{section['slot']}:{key}" in edits, (section["slot"], key)
            elif f.kind == "image" and value:
                assert f"{section['slot']}:{key}" in images, (section["slot"], key)
            elif f.kind == "action" and value["kind"] != "none":
                assert f"{section['slot']}:{key}.label" in edits, (section["slot"], key)
            elif f.kind == "list":
                for i, item in enumerate(value):
                    for sub in f.item:
                        v = item.get(sub.key)
                        if sub.kind in ("text", "textarea") and v and (section["type"], sub.key) not in NOT_INLINE:
                            assert f"{section['slot']}:{key}.{i}.{sub.key}" in edits, (section["slot"], key, i, sub.key)
                        if sub.kind == "image" and v:
                            assert f"{section['slot']}:{key}.{i}.{sub.key}" in images, (section["slot"], key, i)


def _emptied(snap, keep=("hero", "contacts")):
    data = clinic_data.spec(snap.ref.to_dict())
    for s in data["sections"]:
        if s["slot"] not in keep:
            s["content"] = {k: ([] if isinstance(v, list) else None if k.startswith("image") else
                                {"kind": "none", "label": "", "target": ""} if isinstance(v, dict) else
                                v if isinstance(v, bool) else "") for k, v in s["content"].items()}
    spec = load(data)
    check_against(spec, snap.manifest())
    return spec


def test_placeholders_only_in_the_editor_and_empty_sections_skipped_on_the_client_page(snap):
    spec = _emptied(snap)
    preview = render2.render(snap, spec, mode="preview", assets={}, origin=ORIGIN, now=NOW)
    public = render2.render(snap, spec, mode="public", assets={}, origin=ORIGIN, now=NOW)
    for text in ("Додайте переваги клініки", "Додайте напрями лікування", "Додайте лікарів", "Додайте обладнання й технології",
                 "Додайте етапи візиту", "Додайте текст заклику", "Додайте справжні відгуки", "Додайте фотографії",
                 "Додайте умови запису"):
        assert text in preview.html and text not in public.html, text
    assert 'class="ps-ph' not in public.html
    assert set(public.skipped) == {"care", "services", "doctors", "technology", "journey", "consult", "reviews", "faq",
                                   "about", "interior"}
    assert {"route", "appointment"} <= set(public.sections)                  # the address / phones are worth showing


@pytest.mark.parametrize("section,key,marker", [("hero", "show_facts", 'class="cp-wrap cp-facts"'),
                                                ("contacts", "show_hours", "Графік роботи</h3>"),
                                                ("contacts", "show_map", "Відкрити на мапі"),
                                                ("contacts", "show_socials", 'class="cp-socials"'),
                                                ("route", "show_map", "Прокласти маршрут")])
def test_switches_of_sections_work(snap, section, key, marker):
    assert marker in page(snap).html
    data = clinic_data.spec(snap.ref.to_dict())
    next(s for s in data["sections"] if s["slot"] == section)["content"][key] = False
    assert marker not in page(snap, load(data)).html


def test_section_order_and_visibility_follow_the_spec(snap):
    data = clinic_data.spec(snap.ref.to_dict())
    by_slot = {s["slot"]: s for s in data["sections"]}
    by_slot["doctors"]["order"], by_slot["care"]["order"] = 2, 4
    by_slot["technology"]["visible"] = False
    by_slot["faq"]["in_nav"] = False
    html = page(snap, load(data)).html
    ids = re.findall(r'<section id="([^"]+)"', html)
    assert ids[:4] == ["hero", "doctors", "services", "care"] and "technology" not in ids
    nav = re.search(r'<nav class="cp-nav".*?</nav>', html, re.S).group(0)
    assert 'href="#faq"' not in nav and 'href="#technology"' not in nav and 'href="#doctors"' in nav


def test_layout_variants_follow_the_content(snap):
    html = page(snap).html
    assert "cp-bento--n4 cp-bento--feature" in html and "cp-steps--n4" in html and "cp-mosaic--3" in html
    assert 'role="tablist"' in html and html.count('role="tab"') == 3                    # 3 treatment areas
    assert "cp-team--scroll" in html and 'data-count' in html                            # 4 doctors scroll, 3 reviews slide
    data = clinic_data.spec(snap.ref.to_dict())
    by_slot = {s["slot"]: s for s in data["sections"]}
    by_slot["services"]["content"]["items"] = by_slot["services"]["content"]["items"][:1]
    by_slot["doctors"]["content"]["members"] = by_slot["doctors"]["content"]["members"][:3]
    by_slot["reviews"]["content"]["items"] = by_slot["reviews"]["content"]["items"][:1]
    few = page(snap, load(data)).html
    assert 'role="tablist"' not in few and "cp-team--scroll" not in few and "data-count" not in few   # no controls without a choice


# ---------- template settings change the page ----------

def test_palette_custom_colours_and_motion(snap):
    base = page(snap)
    assert "--accent:#2f6bd8" in base.css and 'data-intensity="subtle"' in base.html
    assert re.search(r'<html[^>]+class="[^"]*\btheme-light\b', base.html) and "data-scene" not in base.html
    noc = snap.manifest()["palettes"]["nocturne"]["colors"]
    dark = page(snap, rich(snap, theme={"palette": "nocturne", "colors": noc, "extra": {}})).html
    assert re.search(r'<html[^>]+class="[^"]*\btheme-dark\b', dark)
    colours = {"background": "#fafafa", "surface": "#eeeeee", "text": "#111111", "muted": "#555555",
               "accent": "#123abc", "accent_2": "#654321", "line": "#dddddd"}
    custom = page(snap, rich(snap, theme={"palette": "custom", "colors": colours, "extra": {}},
                             motion={"enabled": False, "intensity": "expressive"}))
    assert "--accent:#123abc" in custom.css and "--bg:#fafafa" in custom.css and 'data-intensity="expressive"' in custom.html
    assert re.search(r'<html[^>]+class="[^"]*\banim-off\b', custom.html)
    assert "--fs-h1:clamp(2.5rem, 5.4vw, 5.25rem)" in base.css and '"Onest Variable"' in base.css and '"Golos Text Variable"' in base.css
    with pytest.raises(Exception):                                            # no scene: 3D parameters are refused
        rich(snap, scene={"enabled": False, "quality": "auto", "params": {"beam": 0.5}})


def test_call_bar_has_call_and_booking_and_follows_the_setting(snap):
    html = page(snap).html
    bar = re.search(r'<div class="tpl-callbar cp-callbar">.*?</div>', html, re.S).group(0)
    assert 'href="tel:+380322345678"' in bar and 'href="#appointment"' in bar
    off = page(snap, rich(snap, responsive={"mobile_menu": "drawer", "call_bar": False, "mobile_columns": 1, "reduce_decor": True})).html
    assert "cp-callbar" not in off


def test_a_business_without_contacts_renders_on_the_client_page(registry):
    """No phones / e-mail / socials: the booking section is skipped, and the templates that ask for
    "the booking section, if any" (header, CTA links) must not fail — also noir-cinema 1.0.0."""
    for tid in ("clinic-pure", "noir-cinema"):
        s = take(registry, TemplateRef(tid, "1.0.0", registry.get_template(tid, "1.0.0").package_hash))
        data = (clinic_data if tid == "clinic-pure" else __import__("tests.noir_data", fromlist=["spec"])).spec(s.ref.to_dict())
        data["business"].update(phones=[], emails=[], socials=[])
        for sec in data["sections"]:
            if sec["type"] in ("booking", "cta", "hero"):
                for k in ("primary", "secondary"):
                    sec["content"][k] = {"kind": "none", "label": "", "target": ""}
                if sec["type"] == "booking":
                    sec["content"]["note"] = ""
        spec = load(data)
        check_against(spec, s.manifest())
        result = render2.render(s, spec, mode="public", assets={}, origin=ORIGIN, now=NOW)
        assert result.html.startswith("<!doctype html>") and not [x for x in result.sections if x in ("appointment", "ticket")]
        assert 'href="#appointment"' not in result.html and 'href="#ticket"' not in result.html   # no link to a skipped section


# ---------- exact reproduction ----------

MODES = ("preview", "editable", "public", "export")


@pytest.mark.parametrize("mode", MODES)
def test_golden_pages(snap, mode):
    """The pinned version renders byte-for-byte the same page (regenerate only on purpose)."""
    html = page(snap, mode=mode).html
    assert html == page(snap, mode=mode).html
    golden = (GOLDEN / f"{mode}.html").read_text(encoding="utf-8")
    assert html == golden, f"clinic-pure {mode} page changed: compare with tests/golden/clinic/{mode}.html"


def test_a_changed_package_file_is_refused(tmp_path):
    import shutil
    from app.services.template_library.errors import LibraryError
    root = tmp_path / "store"
    shutil.copytree(C.STORE_DIR, root)
    css = root / "templates" / "clinic-pure" / "1.0.0" / "styles" / "clinic.css"
    css.write_text(css.read_text(encoding="utf-8") + "\n/* changed */\n", encoding="utf-8")
    reg = Registry(root)
    assert not next(e for e in reg.entries.values() if e.key.label == "template:clinic-pure@1.0.0").usable
    assert next(e for e in reg.entries.values() if e.key.label == "template:noir-cinema@1.0.0").usable
    with pytest.raises(LibraryError):
        reg.get_template("clinic-pure", "1.0.0")


# ---------- export, publication, library route, CSP ----------

def test_export_files_are_complete_without_three_and_every_reference_resolves(snap):
    result = page(snap, mode="export")
    files = {f.path: f for f in result.files}
    assert all(FILE_RE.match(p) for p in files)
    assert not any("three" in p or "ps-scenes" in p for p in files)          # no 3D: the vendor bundle stays out
    assert len([p for p in files if p.startswith("assets/fonts/")]) == 6
    assert {"assets/licenses/onest-5.3.1-OFL.txt", "assets/licenses/golos-text-5.3.0-OFL.txt", "assets/licenses/tpl-NOTICE.txt",
            "assets/licenses/core-1.0.0-LICENSE.txt"} <= set(files)
    html = result.html
    assert "/demo-studio/library/" not in html and "Content-Security-Policy" not in html
    refs = set(re.findall(r'(?:src|href)="([^"#][^"]*)"', html))
    local = {r for r in refs if not r.startswith(("tel:", "mailto:", "https://", "viber://"))}
    known = set(files) | {"assets/css/style.css", "assets/js/main.js"}
    missing = {r for r in local if r not in known and not r.startswith("http://testserver/api/demo-studio/assets/")}
    assert missing == set(), missing
    for css_url in re.findall(r'url\("?(\.\./[^")]+)"?\)', result.css):
        assert "assets/" + css_url[3:] in files, css_url


@pytest.fixture()
def real_library(client, monkeypatch):
    monkeypatch.delenv("TEMPLATE_LIBRARY_DIR", raising=False)
    library.reset()
    yield client
    library.reset()


def make_demo(client, name="Клініка «Ясен»", **kw):
    lead = create_business(client, name, email="care@yasen.example", **kw)
    response = client.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "clinic-pure"})
    assert response.status_code == 201, response.text
    return response.json()


def test_new_demo_from_the_real_library_and_the_editor_catalog(real_library):
    app = real_library
    demo = make_demo(app)
    spec = detail(app, demo["id"])["site_spec"]
    assert spec["library"]["template"] == "clinic-pure" and spec["library"]["version"] == "1.0.0"
    assert [s["title"] for s in spec["sections"]] == ["Головна", "Переваги", "Напрями", "Лікарі", "Технології", "Етапи візиту",
                                                      "Консультація", "Відгуки", "Питання", "Запис", "Контакти"]
    assert spec["theme"]["palette"] == "pure" and spec["scene"]["enabled"] is False and spec["motion"]["intensity"] == "subtle"
    catalog = app.get(f"{API}/demos/{demo['id']}/editor-catalog").json()["library"]
    assert [p["key"] for p in catalog["palettes"]] == ["pure", "mint", "pearl", "nocturne"] and catalog["scene"] is None
    assert catalog["optional_types"] == ["about", "gallery", "location"] and catalog["required_slots"] == ["hero", "appointment", "contacts"]
    added = app.post(f"{API}/spec/sections", json={"spec": spec, "type": "about", "after": None})
    assert added.status_code == 200 and added.json()["section_id"] == "about"
    about = next(s for s in added.json()["spec"]["sections"] if s["id"] == "about")
    assert about["title"] == "Про клініку" and added.json()["spec"]["sections"][-1]["slot"] == "contacts"


def test_full_demo_saves_reopens_and_publishes_on_the_public_server(real_library):
    app = real_library
    demo = make_demo(app)
    ids = {i: upload(app, demo["id"], clinic_data.photo(i, 320, 240), f"p{i}.jpg", "image/jpeg").json()["id"] for i in clinic_data.ASSET_IDS}
    ref = detail(app, demo["id"])["site_spec"]["library"]
    full = clinic_data.remap(clinic_data.spec(ref), ids)
    assert save(app, demo["id"], full, 1).status_code == 200
    first = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    again = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    assert first == again and 'data-template="clinic-pure@1.0.0"' in first
    export = app.get(f"{API}/demos/{demo['id']}/export")
    names = zipfile.ZipFile(io.BytesIO(export.content)).namelist()
    assert not any("three" in n for n in names) and sum(n.endswith(".woff2") for n in names) == 6
    assert sum("assets/images/" in n for n in names) >= 14
    published = app.post(f"{API}/demos/{demo['id']}/publication")
    assert published.status_code == 200, published.text
    token = published.json()["url"].rstrip("/").rsplit("/", 1)[1]
    root = get_settings().effective_public_site_dir
    assert str(get_settings().storage_dir) in str(root)                       # temporary, never real sites
    manifest = read_manifest(root / "sites" / token)
    with TestClient(create_public_app(PublicConfig(site_dir=root)), base_url="http://demo.test") as public:
        index = public.get(f"/d/{token}/")
        assert index.status_code == 200 and index.headers["content-security-policy"] == PUBLIC_CSP
        assert "connect-src" not in PUBLIC_CSP and "unsafe" not in PUBLIC_CSP
        types = {"html": index.headers["content-type"].split(";")[0]}
        for path in manifest["files"]:
            if path == "index.html":
                continue
            r = public.get(f"/d/{token}/{path}")
            assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff", path
            types[path.rsplit(".", 1)[1]] = r.headers["content-type"].split(";")[0]
        assert types == {"html": "text/html", "css": "text/css", "js": "text/javascript", "woff2": "font/woff2",
                         "jpg": "image/jpeg", "txt": "text/plain"}


def test_a_new_demo_for_a_business_without_contacts_opens_on_p(real_library):
    app = real_library
    lead = app.post("/api/crm/leads", json={"name": "Клініка без контактів"}).json()
    LATEST = {"clinic-pure": "1.0.0", "noir-cinema": "1.0.2"}          # a new demo takes the latest released version
    for tid in ("clinic-pure", "noir-cinema"):
        demo = app.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": tid}).json()
        token = app.post(f"{API}/demos/{demo['id']}/share").json()["url"].rstrip("/").rsplit("/", 1)[1]
        r = app.get(f"/p/{token}")
        assert r.status_code == 200 and f'data-template="{tid}@{LATEST[tid]}"' in r.text, (tid, r.status_code)


def test_library_route_serves_clinic_files_with_safe_headers(real_library):
    app = real_library
    css = app.get("/demo-studio/library/template/clinic-pure/1.0.0/styles/clinic.css")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    assert css.headers["x-content-type-options"] == "nosniff" and "immutable" in css.headers["cache-control"]
    font = app.get("/demo-studio/library/font/onest/5.3.1/files/onest-cyrillic-wght-normal.woff2")
    assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
    for bad in ("/demo-studio/library/template/clinic-pure/1.0.0/template.json",
                "/demo-studio/library/template/clinic-pure/1.0.0/sections/hero.html",
                "/demo-studio/library/template/clinic-pure/1.0.0/components/macros.html",
                "/demo-studio/library/font/onest/5.3.0/files/onest-cyrillic-wght-normal.woff2"):
        assert app.get(bad).status_code == 404, bad


def test_page_csp_allows_only_the_library_route(snap):
    csp = page(snap, mode="preview").csp
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp and "connect-src" not in csp and "*" not in csp
    sources = {s for s in csp.replace(";", " ").split() if s.startswith("http")}
    assert sources <= {f"{ORIGIN}/demo-studio/library/", ORIGIN}
    assert "font-src http://testserver/demo-studio/library/;" in csp
    degraded = render2.render(snap, rich(snap), mode="public", assets=ASSETS, origin=None, now=NOW)
    assert "/demo-studio/library/" not in degraded.html and 'class="cp-hero__title"' in degraded.html   # no trusted origin: system fonts


def write_golden(snapshot) -> None:
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for mode in MODES:
        (GOLDEN / f"{mode}.html").write_text(page(snapshot, mode=mode).html, encoding="utf-8", newline="\n")
    print("written", ", ".join(MODES))


if __name__ == "__main__" and "--write" in sys.argv:
    reg = Registry()
    write_golden(take(reg, TemplateRef("clinic-pure", "1.0.0", reg.get_template("clinic-pure", "1.0.0").package_hash)))
