"""Demo Studio 2.0, stage 8: beauty-spa 1.0.0 — the fourth template of the library (beauty salon,
spa, cosmetology) — and the font packages it adds (Noto Serif Display 5.3.0 with its italic,
Montserrat 5.3.0), read from the app's REAL store (released and locked). It reuses engine core
1.0.0, has no 3D scene and one procedural picture (images/stones.webp).

Covered: the store and its lock (the three earlier templates keep their hashes), licences and
sources, fonts (Ukrainian coverage, faces), the procedural still life, the contrast of every
palette (also in the inverted footer), every field the editor offers is on the page (and inline
editable), placeholders only in the editor (with this template's own hints), every switch and
template setting changes the page, the layouts follow the content and offer no control without
a choice, nothing is invented (the ribbon lists only real services, no photo -> the still life),
exact reproduction (golden HTML of all four modes), the ZIP / publication files, the public server,
the library route and the page CSP; a business without contacts renders on /p/.
Browser checks (fonts, motion, menu, stage, carousels, palettes, mobile, file://): _tools/beauty_browser.mjs.
Regenerate the golden pages only on purpose: python -B -m tests.test_beauty_spa --write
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
from app.services.template_library.registry import Registry
from app.services.template_library.snapshot import TemplateRef, take
from tests import beauty_data
from tests.demo_data import create_business, detail, save, upload

API = "/api/demo-studio"
GOLDEN = Path(__file__).parent / "golden" / "beauty"
TOOLS = Path(__file__).resolve().parents[1] / "scripts" / "library"
NOW = datetime(2026, 11, 10, tzinfo=timezone.utc)
ORIGIN = "http://testserver"
ASSETS = {i: AssetRef(url=f"{ORIGIN}/api/demo-studio/assets/{i}/file", width=1200, height=900) for i in beauty_data.ASSET_IDS}
# Shown on the page but not inline-editable in the preview (edited in the section form): gallery alt texts are attributes.
NOT_INLINE = {("gallery", "alt")}
# The released packages of stages 4-6: stage 8 must not change any of them (render hashes of the lock).
EARLIER = {"template:noir-cinema@1.0.0": "47f617afa3cfb19e7db1093b0a11230ead9436378ccb08a6b3bb077423455a56",
           "template:clinic-pure@1.0.0": "6db2c9ec230c377d86416b6e102f0530bf4a7f474d1364cb76de2231a4257db5",
           "template:aurora-glass@1.0.0": "2ed295a011346ebdbf2b51865e4205ecf8ffada6ca887a47c01e532040119a52",
           "template:aurora-glass@1.1.0": "0e21fb10772b58c4e03df9b3733aadf780a4f2af4d76e6501be8e6a2416c3800"}
PALETTES = ("linen", "sage", "powder", "cacao")


@pytest.fixture(scope="module")
def registry():
    return Registry()                       # the app's real store


@pytest.fixture(scope="module")
def snap(registry):
    entry = registry.get_template("beauty-spa", "1.0.0")
    return take(registry, TemplateRef("beauty-spa", "1.0.0", entry.package_hash))


def rich(snap, **over):
    spec = load(beauty_data.spec(snap.ref.to_dict(), **over))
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


def section_data(slot, data=None):
    return next(s for s in (data or {"sections": beauty_data.SECTIONS})["sections"] if s["slot"] == slot)


# ---------- the store ----------

def test_store_has_beauty_spa_and_its_packages_released_and_locked_earlier_ones_untouched(registry):
    assert registry.problems == {}
    labels = {e.key.label for e in registry.entries.values()}
    assert {"template:beauty-spa@1.0.0", "font:noto-serif-display@5.3.0", "font:montserrat@5.3.0", "engine:core@1.0.0"} <= labels
    assert all(e.usable and e.status == "released" for e in registry.entries.values())
    lock = json.loads((C.STORE_DIR / C.LOCK_FILE).read_text(encoding="utf-8"))["packages"]
    assert {label: rec["render"] for label, rec in lock.items()} == {e.key.label: e.package_hash for e in registry.entries.values()}
    assert {label: lock[label]["render"] for label in EARLIER} == EARLIER        # noir, clinic, both aurora versions
    assert len(lock) == 19                                                        # 14 of stages 4-6 + 3 of stage 8 + noir-cinema 1.0.1 and 1.0.2


def test_template_manifest(snap):
    m = snap.manifest()
    assert m["id"] == "beauty-spa" and m["categories"] == ["beauty_salon", "spa"]
    assert list(m["palettes"]) == list(PALETTES) and m["default_palette"] == "linen"
    assert [d["id"] for d in m["dependencies"]] == ["core", "noto-serif-display", "montserrat"]
    assert [s["slot"] for s in m["sections"]] == ["hero", "services", "principles", "masters", "gallery", "reviews", "booking", "contacts"]
    assert [s["slot"] for s in m["optional_sections"]] == ["about", "prices", "faq"]
    assert {s["slot"] for s in m["sections"] if s.get("required")} == {"hero", "booking", "contacts"}
    assert all(s["title"]["uk"] and s["title"]["en"] for s in m["sections"][1:] + m["optional_sections"])
    assert "scene" not in m and not m.get("external") and not m.get("libraries")              # no 3D, no CDN, no GSAP
    assert [f for f in m["files"] if f.startswith(("images/", "models/", "previews/"))] == ["images/stones.webp"]


def test_it_is_its_own_design_not_a_copy_of_the_other_templates(registry, snap):
    """A new id with its own files: no file of noir-cinema, clinic-pure or aurora-glass (any version) is reused."""
    mine = {snap.files[f"template/{p}"] for p in snap.manifest()["files"] if not p.startswith("licenses/")}
    for tid, version in (("noir-cinema", "1.0.0"), ("clinic-pure", "1.0.0"), ("aurora-glass", "1.0.0"), ("aurora-glass", "1.1.0")):
        other = take(registry, TemplateRef(tid, version, registry.get_template(tid, version).package_hash))
        theirs = {other.files[f"template/{p}"] for p in other.manifest()["files"] if not p.startswith("licenses/")}
        assert not mine & theirs, tid
        assert other.manifest()["typography"]["heading"]["font"] != "noto-serif-display"
    css = snap.files["template/styles/beauty.css"].decode("utf-8")
    assert not re.search(r"\.(nc|cp|ag)-", css)                                   # no class of another template


def test_licences_and_sources_are_recorded(snap):
    m = snap.manifest()
    files = set(m["files"])
    covered = {p for entry in m["licenses"] for p in entry["paths"]}
    assert files - covered == {"licenses/NOTICE.txt"} and {e["license"] for e in m["licenses"]} == {"own", "generated"}
    notice = snap.files["template/licenses/NOTICE.txt"].decode("utf-8")
    assert "жодних фотографій" in notice and "Noto Serif Display" in notice and "Montserrat" in notice and "seed 1928" in notice
    for font, version in (("noto-serif-display", "5.3.0"), ("montserrat", "5.3.0")):
        _, raw = shared_manifest("font", font, version)
        dep = npm_integrity(f"@fontsource-variable/{font}")
        assert raw["license"] == "OFL-1.1" and dep["integrity"] in raw["source"] and dep["version"] == version


@pytest.mark.parametrize("font,version,family,styles", [("noto-serif-display", "5.3.0", "Noto Serif Display Variable", {"normal", "italic"}),
                                                        ("montserrat", "5.3.0", "Montserrat Variable", {"normal"})])
def test_fonts_cover_ukrainian_and_declare_every_face(font, version, family, styles):
    folder, raw = shared_manifest("font", font, version)
    info = raw["font"]
    assert info["family"] == family and all(ch in info["coverage"] for ch in C.REQUIRED_GLYPHS + "ʼ’«»—№")
    assert "cmap" in info["verified_by"]                                     # the font's own table, not the CSS
    woff = sorted(f for f in raw["files"] if f.endswith(".woff2"))
    assert sorted(face["file"] for face in info["faces"]) == woff and len(woff) == 3 * len(styles)
    assert {face["style"] for face in info["faces"]} == styles
    for face in info["faces"]:
        assert (folder / face["file"]).read_bytes()[:4] == b"wOF2"
        if "-cyrillic-wght" in face["file"]:
            assert "U+0490-0491" in face["unicode_range"]                    # Ґ ґ
        if "-cyrillic-ext-" in face["file"]:
            assert "U+20B4" in face["unicode_range"]                         # ₴
    assert "SIL OPEN FONT LICENSE" in (folder / "licenses" / "OFL.txt").read_text(encoding="utf-8").upper()


def test_the_still_life_is_procedural_and_reproducible(snap, tmp_path):
    """images/stones.webp is made by make_art.py (fixed seed, Pillow only): rebuilding gives the same bytes."""
    import subprocess
    stored = snap.files["template/images/stones.webp"]
    assert stored[:4] == b"RIFF" and stored[8:12] == b"WEBP" and len(stored) < 120_000
    subprocess.run([sys.executable, "-I", str(TOOLS / "make_art.py"), str(tmp_path), "beauty"], check=True)
    assert (tmp_path / "images" / "stones.webp").read_bytes() == stored


# ---------- palettes: readable everywhere ----------

def _mix(a: str, b: str, share: float) -> str:
    """CSS color-mix(in srgb, a share, b): a straight mix of the sRGB channels."""
    pa, pb = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(pa, pb))


@pytest.mark.parametrize("key", PALETTES)
def test_every_palette_has_readable_text(snap, key):
    c = snap.manifest()["palettes"][key]["colors"]
    on_accent = "#0b0b0b" if v1._contrast(c["accent"], "#0b0b0b") >= v1._contrast(c["accent"], "#ffffff") else "#ffffff"
    pairs = {"text/bg": (c["text"], c["background"]), "text/surface": (c["text"], c["surface"]),
             "muted/bg": (c["muted"], c["background"]), "muted/surface": (c["muted"], c["surface"]),
             "accent/bg": (c["accent"], c["background"]), "accent/surface": (c["accent"], c["surface"]),
             "button": (on_accent, c["accent"]),
             # the footer is inverted: background = text colour, its muted text = color-mix(bg 70%, text)
             "footer text": (c["background"], c["text"]), "footer muted": (_mix(c["background"], c["text"], .70), c["text"]),
             "footer headings": (c["accent_2"], c["text"])}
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
    for section in beauty_data.SECTIONS:
        for path, value in _texts(section["content"]):
            for line in filter(None, (x.strip() for x in value.split("\n"))):
                assert str(escape(line)) in html, (section["slot"], path, line)
    for asset in ASSETS.values():
        assert asset.url in html                                             # all 14 photos
    for value in ("+380442345678", "+380671112233", "hello@malva.example", "https://instagram.com/malva.example",
                  "09:00–21:00", "10:00–19:00", "За даними Google", "50.4512° N", "ҐґЄєІіЇї ₴ ʼ"):
        assert value in html, value
    assert html.count('href="#booking"') >= 8       # header, menu, seal, hero button, each service, each master, prices, footer, call bar


def test_every_text_field_is_inline_editable_in_the_editor(snap):
    html = page(snap, mode="editable").html
    edits = set(re.findall(r'data-ps-edit="([^"]+)"', html))
    images = set(re.findall(r'data-ps-img="([^"]+)"', html))
    for section in beauty_data.SECTIONS:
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
                            if sub.key == "group" and i and value[i - 1].get("group") == v:
                                continue                                     # a price group is edited on its first row
                            assert f"{section['slot']}:{key}.{i}.{sub.key}" in edits, (section["slot"], key, i, sub.key)
                        if sub.kind == "image" and v:
                            assert f"{section['slot']}:{key}.{i}.{sub.key}" in images, (section["slot"], key, i)


def _emptied(snap, keep=("hero", "contacts")):
    data = beauty_data.spec(snap.ref.to_dict())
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
    for text in ("Додайте послуги й процедури", "Додайте, чим особливий салон", "Додайте майстрів", "Додайте фотографії робіт",
                 "Додайте справжні відгуки", "Додайте умови запису", "Додайте актуальні ціни",
                 "Додайте питання", "Додайте фото салону"):
        assert text in preview.html and text not in public.html, text
    assert 'class="ps-ph' not in public.html
    assert set(public.skipped) == {"services", "principles", "masters", "gallery", "reviews", "about", "prices", "faq"}
    assert "booking" in public.sections                                       # the phones / hours are worth showing


def test_no_photo_shows_the_still_life_and_nothing_invented(snap):
    data = beauty_data.spec(snap.ref.to_dict())
    section_data("hero", data)["content"]["image"] = None
    for item in section_data("services", data)["content"]["items"]:
        item["image"] = None
    html = page(snap, load(data)).html
    hero = re.search(r'<section id="hero".*?</section>', html, re.S).group(0)
    assert "bs-plate__art" in hero and "images/stones.webp" in hero and "bs-pebble" not in hero
    assert "bs-svc__shot--art" in html                                        # the menu stage too
    ribbon = re.search(r'<div class="bs-ribbon".*?</div>\n</div>', html, re.S).group(0)
    assert re.findall(r"<span>([^<]+)</span>", ribbon) == ["Догляд за обличчям", "Масаж спини й шиї", "Манікюр із покриттям"] * 2
    section_data("services", data)["content"]["items"] = []
    assert "bs-ribbon" not in page(snap, load(data)).html                     # no services, no ribbon
    degraded = render2.render(snap, load(data), mode="public", assets={}, origin=None, now=NOW).html
    assert "bs-plate--bare" in degraded and "stones.webp" not in degraded     # no trusted origin: a CSS stone, no request


@pytest.mark.parametrize("section,key,marker", [("hero", "show_facts", 'class="bs-facts"'),
                                                ("contacts", "show_hours", "<dt>Графік роботи</dt>"),
                                                ("contacts", "show_map", "Відкрити на мапі"),
                                                ("contacts", "show_socials", "<dt>Соцмережі</dt>")])
def test_switches_of_sections_work(snap, section, key, marker):
    assert marker in page(snap).html
    data = beauty_data.spec(snap.ref.to_dict())
    section_data(section, data)["content"][key] = False
    assert marker not in page(snap, load(data)).html


def test_section_order_and_visibility_follow_the_spec(snap):
    data = beauty_data.spec(snap.ref.to_dict())
    by_slot = {s["slot"]: s for s in data["sections"]}
    by_slot["masters"]["order"], by_slot["services"]["order"] = 2, 4
    by_slot["gallery"]["visible"] = False
    by_slot["faq"]["in_nav"] = False
    html = page(snap, load(data)).html
    ids = re.findall(r'<section id="([^"]+)"', html)
    assert ids[:4] == ["hero", "masters", "principles", "services"] and "gallery" not in ids
    nav = re.search(r'<nav class="bs-nav".*?</nav>', html, re.S).group(0)
    assert 'href="#faq"' not in nav and 'href="#gallery"' not in nav and 'href="#masters"' in nav


def test_layout_variants_follow_the_content_and_no_control_without_a_choice(snap):
    html = page(snap).html
    assert "bs-why__list--n4" in html and "bs-look__grid--6" in html and "bs-team--n4 bs-team--scroll" in html
    assert 'data-count' in html and html.count('data-shot="') == 2                 # 3 reviews slide; 2 services with photos
    data = beauty_data.spec(snap.ref.to_dict())
    by_slot = {s["slot"]: s for s in data["sections"]}
    by_slot["masters"]["content"]["members"] = by_slot["masters"]["content"]["members"][:3]
    by_slot["reviews"]["content"]["items"] = by_slot["reviews"]["content"]["items"][:1]
    by_slot["gallery"]["content"]["images"] = by_slot["gallery"]["content"]["images"][:2]
    few = re.search(r"<main.*</main>", page(snap, load(data)).html, re.S).group(0)   # (the inline runtime.js names them too)
    assert "bs-team--scroll" not in few and "data-count" not in few and "data-prev" not in few   # no buttons without a choice
    assert "bs-look__grid--2" in few and "bs-team--n3" in few


# ---------- template settings change the page ----------

def test_palette_custom_colours_and_motion(snap):
    base = page(snap)
    assert "--accent:#94573c" in base.css and 'data-intensity="subtle"' in base.html
    assert re.search(r'<html[^>]+class="[^"]*\btheme-light\b', base.html) and "data-scene" not in base.html
    cacao = snap.manifest()["palettes"]["cacao"]["colors"]
    dark = page(snap, rich(snap, theme={"palette": "cacao", "colors": cacao, "extra": {}})).html
    assert re.search(r'<html[^>]+class="[^"]*\btheme-dark\b', dark)
    colours = {"background": "#fafafa", "surface": "#eeeeee", "text": "#111111", "muted": "#555555",
               "accent": "#123abc", "accent_2": "#654321", "line": "#dddddd"}
    custom = page(snap, rich(snap, theme={"palette": "custom", "colors": colours, "extra": {}},
                             motion={"enabled": False, "intensity": "expressive"}))
    assert "--accent:#123abc" in custom.css and "--bg:#fafafa" in custom.css and 'data-intensity="expressive"' in custom.html
    assert re.search(r'<html[^>]+class="[^"]*\banim-off\b', custom.html)
    assert "--fs-h1:clamp(2.75rem, 6.4vw, 6.5rem)" in base.css
    assert '"Noto Serif Display Variable"' in base.css and '"Montserrat Variable"' in base.css and "font-style:italic" in base.css
    with pytest.raises(Exception):                                            # no scene: 3D parameters are refused
        rich(snap, scene={"enabled": False, "quality": "auto", "params": {"beam": 0.5}})


def test_call_bar_has_call_and_booking_and_follows_the_setting(snap):
    html = page(snap).html
    bar = re.search(r'<div class="tpl-callbar bs-callbar">.*?</div>', html, re.S).group(0)
    assert 'href="tel:+380442345678"' in bar and 'href="#booking"' in bar
    off = page(snap, rich(snap, responsive={"mobile_menu": "drawer", "call_bar": False, "mobile_columns": 1, "reduce_decor": True})).html
    assert "bs-callbar" not in off


def test_a_business_without_contacts_renders_on_the_client_page(snap):
    """No phones / e-mail / socials: the booking section is skipped and nothing links to it."""
    data = beauty_data.spec(snap.ref.to_dict())
    data["business"].update(phones=[], emails=[], socials=[], hours=[])
    for sec in data["sections"]:
        if sec["type"] in ("booking", "hero"):
            for k in ("primary", "secondary"):
                sec["content"][k] = {"kind": "none", "label": "", "target": ""}
            if sec["type"] == "booking":
                sec["content"].update(note="", lede="")
    spec = load(data)
    check_against(spec, snap.manifest())
    result = render2.render(snap, spec, mode="public", assets={}, origin=ORIGIN, now=NOW)
    assert result.html.startswith("<!doctype html>") and "booking" not in result.sections
    assert 'href="#booking"' not in result.html and "bs-seal" not in result.html and 'href="tel:' not in result.html


# ---------- exact reproduction ----------

MODES = ("preview", "editable", "public", "export")


@pytest.mark.parametrize("mode", MODES)
def test_golden_pages(snap, mode):
    """The pinned version renders byte-for-byte the same page (regenerate only on purpose)."""
    html = page(snap, mode=mode).html
    assert html == page(snap, mode=mode).html
    golden = (GOLDEN / f"{mode}.html").read_text(encoding="utf-8")
    assert html == golden, f"beauty-spa {mode} page changed: compare with tests/golden/beauty/{mode}.html"


def test_a_changed_package_file_is_refused(tmp_path):
    import shutil
    from app.services.template_library.errors import LibraryError
    root = tmp_path / "store"
    shutil.copytree(C.STORE_DIR, root)
    css = root / "templates" / "beauty-spa" / "1.0.0" / "styles" / "beauty.css"
    css.write_text(css.read_text(encoding="utf-8") + "\n/* changed */\n", encoding="utf-8")
    reg = Registry(root)
    usable = {e.key.label: e.usable for e in reg.entries.values()}
    assert not usable["template:beauty-spa@1.0.0"]
    assert all(usable[label] for label in EARLIER)
    with pytest.raises(LibraryError):
        reg.get_template("beauty-spa", "1.0.0")


# ---------- export, publication, library route, CSP ----------

def test_export_files_are_complete_without_three_and_every_reference_resolves(snap):
    result = page(snap, mode="export")
    files = {f.path: f for f in result.files}
    assert all(FILE_RE.match(p) for p in files)
    assert not any("three" in p or "ps-scenes" in p for p in files)          # no 3D: the vendor bundle stays out
    assert len([p for p in files if p.startswith("assets/fonts/")]) == 9
    assert any(p.endswith("stones.webp") for p in files)
    assert {"assets/licenses/noto-serif-display-5.3.0-OFL.txt", "assets/licenses/montserrat-5.3.0-OFL.txt",
            "assets/licenses/tpl-NOTICE.txt", "assets/licenses/core-1.0.0-LICENSE.txt"} <= set(files)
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


def make_demo(client, name="Студія краси «Мальва»", **kw):
    lead = create_business(client, name, email="hello@malva.example", **kw)
    response = client.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "beauty-spa"})
    assert response.status_code == 201, response.text
    return response.json()


def test_new_demo_from_the_real_library_and_the_editor_catalog(real_library):
    app = real_library
    demo = make_demo(app)
    spec = detail(app, demo["id"])["site_spec"]
    assert spec["library"]["template"] == "beauty-spa" and spec["library"]["version"] == "1.0.0"
    assert [s["title"] for s in spec["sections"]] == ["Головна", "Послуги", "Чому ми", "Майстри", "Галерея", "Відгуки", "Запис", "Контакти"]
    assert spec["theme"]["palette"] == "linen" and spec["scene"]["enabled"] is False and spec["motion"]["intensity"] == "subtle"
    catalog = app.get(f"{API}/demos/{demo['id']}/editor-catalog").json()["library"]
    assert [p["key"] for p in catalog["palettes"]] == list(PALETTES) and catalog["scene"] is None
    assert catalog["optional_types"] == ["about", "pricing", "faq"] and catalog["required_slots"] == ["hero", "booking", "contacts"]
    added = app.post(f"{API}/spec/sections", json={"spec": spec, "type": "pricing", "after": None})
    assert added.status_code == 200 and added.json()["section_id"] == "prices"
    prices = next(s for s in added.json()["spec"]["sections"] if s["id"] == "prices")
    assert prices["title"] == "Прайс" and added.json()["spec"]["sections"][-1]["slot"] == "contacts"


def test_full_demo_saves_a_version_reopens_exports_and_publishes_on_the_public_server(real_library):
    app = real_library
    demo = make_demo(app)
    ids = {i: upload(app, demo["id"], beauty_data.photo(i, 320, 240), f"p{i}.jpg", "image/jpeg").json()["id"] for i in beauty_data.ASSET_IDS}
    ref = detail(app, demo["id"])["site_spec"]["library"]
    full = beauty_data.remap(beauty_data.spec(ref), ids)
    assert save(app, demo["id"], full, 1).status_code == 200
    versions = app.get(f"{API}/demos/{demo['id']}/versions").json()
    assert len(versions["items"]) >= 2                                        # the generated version + the saved one
    first = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    again = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    assert first == again and 'data-template="beauty-spa@1.0.0"' in first
    export = app.get(f"{API}/demos/{demo['id']}/export")
    names = zipfile.ZipFile(io.BytesIO(export.content)).namelist()
    assert not any("three" in n for n in names) and sum(n.endswith(".woff2") for n in names) == 9
    assert sum("assets/images/" in n for n in names) >= 15                    # 14 photos + the still life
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
                         "jpg": "image/jpeg", "webp": "image/webp", "txt": "text/plain"}


def test_a_new_demo_for_a_business_without_contacts_opens_on_p(real_library):
    app = real_library
    lead = app.post("/api/crm/leads", json={"name": "Салон без контактів"}).json()
    demo = app.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "beauty-spa"}).json()
    token = app.post(f"{API}/demos/{demo['id']}/share").json()["url"].rstrip("/").rsplit("/", 1)[1]
    r = app.get(f"/p/{token}")
    assert r.status_code == 200 and 'data-template="beauty-spa@1.0.0"' in r.text and "Додайте" not in r.text


def test_library_route_serves_beauty_files_with_safe_headers(real_library):
    app = real_library
    css = app.get("/demo-studio/library/template/beauty-spa/1.0.0/styles/beauty.css")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    assert css.headers["x-content-type-options"] == "nosniff" and "immutable" in css.headers["cache-control"]
    art = app.get("/demo-studio/library/template/beauty-spa/1.0.0/images/stones.webp")
    assert art.status_code == 200 and art.headers["content-type"] == "image/webp"
    font = app.get("/demo-studio/library/font/noto-serif-display/5.3.0/files/noto-serif-display-cyrillic-wght-italic.woff2")
    assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
    for bad in ("/demo-studio/library/template/beauty-spa/1.0.0/template.json",
                "/demo-studio/library/template/beauty-spa/1.0.0/sections/hero.html",
                "/demo-studio/library/template/beauty-spa/1.0.0/components/macros.html",
                "/demo-studio/library/font/montserrat/5.2.0/files/montserrat-cyrillic-wght-normal.woff2"):
        assert app.get(bad).status_code == 404, bad


def test_page_csp_allows_only_the_library_route(snap):
    csp = page(snap, mode="preview").csp
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp and "connect-src" not in csp and "*" not in csp
    sources = {s for s in csp.replace(";", " ").split() if s.startswith("http")}
    assert sources <= {f"{ORIGIN}/demo-studio/library/", ORIGIN}
    assert "font-src http://testserver/demo-studio/library/;" in csp
    degraded = render2.render(snap, rich(snap), mode="public", assets=ASSETS, origin=None, now=NOW)
    assert "/demo-studio/library/" not in degraded.html and 'class="bs-hero__title"' in degraded.html   # no trusted origin: system fonts


def write_golden(snapshot) -> None:
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for mode in MODES:
        (GOLDEN / f"{mode}.html").write_text(page(snapshot, mode=mode).html, encoding="utf-8", newline="\n")
    print("written", ", ".join(MODES))


if __name__ == "__main__" and "--write" in sys.argv:
    reg = Registry()
    write_golden(take(reg, TemplateRef("beauty-spa", "1.0.0", reg.get_template("beauty-spa", "1.0.0").package_hash)))
