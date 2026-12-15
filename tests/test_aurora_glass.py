"""Demo Studio 2.0, stage 6: aurora-glass — the third real template of the library — read from the
app's REAL store (released and locked):
  template:aurora-glass@1.1.0                the current version: a technology brand or a studio
  template:aurora-glass@1.0.0                the first release (a salon): kept, unchanged and
                                             reproducible, as every released version
  font:unbounded@5.3.0, font:manrope@5.3.0   its two fonts
  vendor:three@0.187.1                       build 2 of the scene bundle: the same Three.js 0.187.0
                                             + projector + the new glass preset (build 1 = 0.187.0 stays)
  engine:core@1.1.0                          the engine files of 1.0.0, byte for byte, -> vendor 0.187.1

Covered: the store and its lock (the packages of stages 4–5 and aurora-glass 1.0.0 unchanged), the
vendor build 2 and the engine 1.1.0, licences and sources, fonts (Ukrainian coverage; Manrope's one
known gap ʼ), the contrast of every palette (also text on glass over the aura), every field the
editor offers is on the page (and inline editable), placeholders only in the editor, every switch
and template setting changes the page, the 3D scene (preset, bundle of build 2, parameters, poster,
off), exact reproduction (golden HTML of all four modes of 1.1.0 and of 1.0.0), the ZIP /
publication files (build 2 only), the public server, the library route, the page CSP; noir-cinema
keeps build 1. Browser checks (scene on the GPU, fonts, motion, menus, tabs, carousels, mobile,
file://): _tools/aurora_browser.mjs. Regenerate the golden pages of 1.1.0 only on purpose:
python -B -m tests.test_aurora_glass --write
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
from app.services.template_library.checksums import render_hash, sha256
from app.services.template_library.registry import Registry
from app.services.template_library.snapshot import TemplateRef, take
from tests import aurora_data, aurora_data_1_0
from tests.demo_data import create_business, detail, save, upload

API = "/api/demo-studio"
GOLDEN = Path(__file__).parent / "golden" / "aurora"
GOLDEN_1_0 = Path(__file__).parent / "golden" / "aurora-1.0.0"
TOOLS = Path(__file__).resolve().parents[1] / "scripts" / "library"
NOW = datetime(2026, 11, 9, tzinfo=timezone.utc)
ORIGIN = "http://testserver"
ASSETS = {i: AssetRef(url=f"{ORIGIN}/api/demo-studio/assets/{i}/file", width=1200, height=1500) for i in range(1, 16)}
VERSION = "1.1.0"
# Shown on the page but not inline-editable in the preview (edited in the section form): a price group
# heading stands for several rows, gallery alt texts are attributes.
NOT_INLINE = {("pricing", "group"), ("gallery", "alt")}
EARLIER = {"template:noir-cinema@1.0.0", "template:clinic-pure@1.0.0", "engine:core@1.0.0", "vendor:three@0.187.0",
           "font:cormorant@5.3.0", "font:commissioner@5.3.0", "font:onest@5.3.1", "font:golos-text@5.3.0",
           # the first release of stage 6
           "template:aurora-glass@1.0.0", "font:unbounded@5.3.0", "font:manrope@5.3.0", "vendor:three@0.187.1", "engine:core@1.1.0"}
NOIR_HASH_STAGE4 = "47f617afa3cf"
AURORA_1_0_HASH = "2ed295a01134"                        # aurora-glass 1.0.0 as released at stage 6


@pytest.fixture(scope="module")
def registry():
    return Registry()                       # the app's real store


def snapshot(registry, version):
    entry = registry.get_template("aurora-glass", version)
    return take(registry, TemplateRef("aurora-glass", version, entry.package_hash))


@pytest.fixture(scope="module")
def snap(registry):
    return snapshot(registry, VERSION)


def rich(snap, data_module=aurora_data, **over):
    spec = load(data_module.spec(snap.ref.to_dict(), **over))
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


def main_of(html):
    return re.search(r"<main.*</main>", html, re.S).group(0)                # (runtime.js names attributes too)


# ---------- the store ----------

def test_store_has_both_aurora_versions_and_their_packages_released_and_locked(registry):
    assert registry.problems == {}
    labels = {e.key.label for e in registry.entries.values()}
    assert labels == EARLIER | {"template:aurora-glass@1.1.0"} | {"template:beauty-spa@1.0.0", "font:noto-serif-display@5.3.0",
                                                                 "font:montserrat@5.3.0"} | {"template:noir-cinema@1.0.1", "template:noir-cinema@1.0.2"}  # + stage 8, noir fixes
    assert all(e.usable and e.status == "released" for e in registry.entries.values())
    lock = json.loads((C.STORE_DIR / C.LOCK_FILE).read_text(encoding="utf-8"))["packages"]
    assert {label: rec["render"] for label, rec in lock.items()} == {e.key.label: e.package_hash for e in registry.entries.values()}
    assert lock["template:noir-cinema@1.0.0"]["render"].startswith(NOIR_HASH_STAGE4)
    assert lock["template:aurora-glass@1.0.0"]["render"].startswith(AURORA_1_0_HASH)
    assert registry.latest("aurora-glass").key.version == VERSION                     # what a NEW demo gets


def test_the_released_packages_are_byte_identical_and_pin_their_dependencies(registry):
    """package.py rebuilt everything: every package released before 1.1.0 kept its hash, and the
    template versions still pin exactly the dependencies they were released with."""
    lock = json.loads((C.STORE_DIR / C.LOCK_FILE).read_text(encoding="utf-8"))["packages"]
    for label in EARLIER:
        kind, rest = label.split(":")
        pid, version = rest.split("@")
        if kind == "template":
            raw = json.loads((C.STORE_DIR / "templates" / pid / version / C.TEMPLATE_MANIFEST).read_text(encoding="utf-8"))
        else:
            raw = shared_manifest(kind, pid, version)[1]
        assert render_hash(raw) == lock[label]["render"], label
    noir = take(registry, TemplateRef("noir-cinema", "1.0.0", registry.get_template("noir-cinema", "1.0.0").package_hash))
    assert [p for p, _ in noir.packages if p.startswith(("engine", "vendor"))] == ["vendor:three@0.187.0", "engine:core@1.0.0"]
    both = [snapshot(registry, v) for v in ("1.0.0", VERSION)]
    assert both[0].packages[1:] == both[1].packages[1:]                     # same engine, scene bundle and fonts


def test_template_manifest(snap):
    m = snap.manifest()
    assert m["version"] == VERSION and m["categories"] == ["tech_studio", "shop"] and "tech_studio" in C.CATEGORIES
    assert list(m["palettes"]) == ["borealis", "indigo", "lagoon", "pearl"] and m["default_palette"] == "borealis"
    assert [p["mood"] for p in m["palettes"].values()] == ["dark", "dark", "dark", "light"]
    assert all(set(p["extra"]) == {"aura"} for p in m["palettes"].values())
    assert m["dependencies"] == [{"kind": "engine", "id": "core", "version": "1.1.0"},
                                 {"kind": "font", "id": "unbounded", "version": "5.3.0"},
                                 {"kind": "font", "id": "manrope", "version": "5.3.0"}]
    assert [s["slot"] for s in m["sections"]] == ["hero", "showcase", "advantages", "capabilities", "statement", "gallery",
                                                  "cases", "faq", "contact", "contacts"]
    assert [s["slot"] for s in m["optional_sections"]] == ["story", "team", "plans", "route"]
    assert {s["slot"] for s in m["sections"] if s.get("required")} == {"hero", "contact", "contacts"}
    assert all(s["title"]["uk"] and s["title"]["en"] for s in m["sections"][1:] + m["optional_sections"])
    scene = m["scene"]
    assert scene["preset"] == "glass" and scene["slot"] == "hero" and scene["poster"] == "images/glass-poster.webp"
    assert list(scene["params"]) == ["refraction", "shimmer", "speed", "cursor_light"]
    assert all(p["label"]["uk"] and p["label"]["en"] for p in scene["params"].values())
    assert not m.get("external") and not m.get("libraries")                                   # no CDN, no GSAP
    assert [f for f in m["files"] if f.startswith(("images/", "models/", "previews/"))] == ["images/glass-poster.webp"]


def test_licences_and_sources_are_recorded(snap):
    m = snap.manifest()
    files = set(m["files"])
    covered = {p for entry in m["licenses"] for p in entry["paths"]}
    assert files - covered == {"licenses/NOTICE.txt"} and {e["license"] for e in m["licenses"]} == {"generated", "own"}
    assert next(e for e in m["licenses"] if e["license"] == "generated")["paths"] == ["images/glass-poster.webp"]
    notice = snap.files["template/licenses/NOTICE.txt"].decode("utf-8")
    assert notice.startswith("aurora-glass 1.1.0") and "жодних фотографій" in notice and "Unbounded" in notice and "0.187.1" in notice
    for font in ("unbounded", "manrope"):
        _, raw = shared_manifest("font", font, "5.3.0")
        dep = npm_integrity(f"@fontsource-variable/{font}")
        assert raw["license"] == "OFL-1.1" and dep["integrity"] in raw["source"] and dep["version"] == "5.3.0"


def test_the_poster_is_the_procedural_art_and_reproducible(registry, snap, tmp_path):
    import subprocess
    out = subprocess.run([sys.executable, "-I", str(TOOLS / "make_art.py"), str(tmp_path), "aurora"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    poster = snap.files["template/images/glass-poster.webp"]
    assert (tmp_path / "images" / "glass-poster.webp").read_bytes() == poster        # the same bytes again
    assert snapshot(registry, "1.0.0").files["template/images/glass-poster.webp"] == poster
    from PIL import Image
    image = Image.open(io.BytesIO(poster))
    assert image.size == (1600, 1000) and image.mode == "RGBA"                       # transparent: tinted by the page


# ---------- the first release stays reproducible ----------

@pytest.mark.parametrize("mode", ("preview", "editable", "public", "export"))
def test_aurora_glass_1_0_0_is_kept_and_renders_exactly_as_released(registry, mode):
    s = snapshot(registry, "1.0.0")
    assert s.manifest()["categories"] == ["beauty_salon", "spa"]
    spec = rich(s, aurora_data_1_0)
    html = render2.render(s, spec, mode=mode, assets={i: ASSETS[i] for i in range(1, 15)}, origin=ORIGIN, now=NOW).html
    assert html == (GOLDEN_1_0 / f"{mode}.html").read_text(encoding="utf-8"), f"aurora-glass 1.0.0 {mode} page changed"


# ---------- vendor build 2 and engine 1.1.0 ----------

def test_vendor_build_2_is_the_same_three_with_the_glass_preset():
    folder1, raw1 = shared_manifest("vendor", "three", "0.187.0")
    folder2, raw2 = shared_manifest("vendor", "three", "0.187.1")
    lock = npm_integrity("three")
    assert raw2["upstream_version"] == raw1["upstream_version"] == lock["version"] == "0.187.0"     # the same Three.js
    assert lock["integrity"] in raw2["source"] and raw2["license"] == "MIT" and raw2["global_name"] == "PSScenes"
    code1 = (folder1 / "files" / "ps-scenes.js").read_text(encoding="utf-8")
    code2 = (folder2 / "files" / "ps-scenes.js").read_text(encoding="utf-8")
    assert code1 != code2 and "uRefract" not in code1 and "uRefract" in code2           # the glass shader: build 2 only
    assert re.search(r"glass:\{build:", code2) and re.search(r"projector:\{build:", code2)
    assert 'version:"2"' in code2.replace(" ", "")
    for pattern in (r"\beval\(", r"new Function\b", r"importScripts", r"\bfetch\(", r"XMLHttpRequest", r"WebSocket",
                    r"\bWorker\(", r"sendBeacon"):
        assert not re.search(pattern, code2), pattern
    assert set(re.findall(r"https?://[^\s\"'`)\\]+", code2)) == {"http://www.w3.org/1999/xhtml"}
    assert (folder2 / "licenses" / "three.txt").read_bytes() == (folder1 / "licenses" / "three.txt").read_bytes()
    notice = (folder2 / "licenses" / "NOTICE.txt").read_text(encoding="utf-8")
    assert "second build" in notice and "upstream 0.187.0" in notice and sha256(code2.encode()) in notice
    build = json.loads((TOOLS / "dist" / "build.json").read_text(encoding="utf-8"))
    assert build["bundle2"]["sha256"] == sha256(code2.encode()) and build["bundle2"]["reproducible"]
    assert build["bundle"]["sha256"] == sha256(code1.encode())                            # build 1 rebuilt identical


def test_engine_1_1_0_is_engine_1_0_0_with_the_scenes_of_build_2():
    _, raw0 = shared_manifest("engine", "core", "1.0.0")
    _, raw1 = shared_manifest("engine", "core", "1.1.0")
    assert raw0["requires"] == [{"kind": "vendor", "id": "three", "version": "0.187.0"}]
    assert raw1["requires"] == [{"kind": "vendor", "id": "three", "version": "0.187.1"}]
    assert {k: v["sha256"] for k, v in raw0["files"].items()} == {k: v["sha256"] for k, v in raw1["files"].items()}
    assert raw1["entry"] == raw0["entry"]


@pytest.mark.parametrize("font,family,missing", [("unbounded", "Unbounded Variable", ""), ("manrope", "Manrope Variable", "ʼ")])
def test_fonts_cover_ukrainian_and_declare_every_face(font, family, missing):
    folder, raw = shared_manifest("font", font, "5.3.0")
    info = raw["font"]
    assert info["family"] == family and "cmap" in info["verified_by"]                    # the font's own table, not the CSS
    assert all(ch in info["coverage"] for ch in C.REQUIRED_GLYPHS + "’«»—№")
    # Manrope has no U+02BC (the letter apostrophe), known since stage 0: recorded, not hidden
    assert ("ʼ" in info["coverage"]) == (missing == "")
    woff = sorted(f for f in raw["files"] if f.endswith(".woff2"))
    assert sorted(face["file"] for face in info["faces"]) == woff and len(woff) == 3
    for face in info["faces"]:
        assert (folder / face["file"]).read_bytes()[:4] == b"wOF2" and face["style"] == "normal"
        if "-cyrillic-wght" in face["file"]:
            assert "U+0490-0491" in face["unicode_range"]                    # Ґ ґ
        if "-cyrillic-ext-" in face["file"]:
            assert "U+20B4" in face["unicode_range"]                         # ₴
    assert "SIL OPEN FONT LICENSE" in (folder / "licenses" / "OFL.txt").read_text(encoding="utf-8").upper()


def test_the_template_text_avoids_the_glyph_manrope_lacks(snap):
    for rel, data in snap.files.items():
        if rel.startswith("template/") and rel.endswith((".html", ".css", ".js")):
            assert "ʼ" not in data.decode("utf-8"), rel


# ---------- palettes: readable everywhere ----------

def _mix(a: str, b: str, share: float) -> str:
    """CSS color-mix(in srgb, a share, b): a straight mix of the sRGB channels."""
    pa, pb = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(pa, pb))


@pytest.mark.parametrize("key", ["borealis", "indigo", "lagoon", "pearl"])
def test_every_palette_has_readable_text(snap, key):
    p = snap.manifest()["palettes"][key]
    c = p["colors"]
    on_accent = "#0b0b0b" if v1._contrast(c["accent"], "#0b0b0b") >= v1._contrast(c["accent"], "#ffffff") else "#ffffff"
    pairs = {"text/bg": (c["text"], c["background"]), "muted/bg": (c["muted"], c["background"]),
             "muted/surface": (c["muted"], c["surface"]), "accent/bg": (c["accent"], c["background"]),
             "button": (on_accent, c["accent"])}
    # glass over the strongest aura spot: the sky shows an aura colour at --sky (.5 light / .34 dark,
    # styles/aurora.css) and the thinnest glass panel is 58 % surface
    sky = .5 if p["mood"] == "light" else .34
    for aura in (c["accent"], c["accent_2"], p["extra"]["aura"]):
        glass = _mix(c["surface"], _mix(aura, c["background"], sky), .58)
        pairs[f"text/glass {aura}"] = (c["text"], glass)
        pairs[f"muted/glass {aura}"] = (c["muted"], glass)
        pairs[f"accent/glass {aura}"] = (c["accent"], glass)
    low = {name: round(v1._contrast(*pair), 2) for name, pair in pairs.items() if v1._contrast(*pair) < 4.5}
    assert low == {}, f"{key}: contrast below 4.5:1 {low}"


def test_the_css_uses_the_aura_opacities_the_contrast_test_assumes(snap):
    css = snap.files["template/styles/aurora.css"].decode("utf-8")
    assert "--sky: .5;" in css and "--sky: .34;" in css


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
    for section in aurora_data.SECTIONS:
        for path, value in _texts(section["content"]):
            for line in filter(None, (x.strip() for x in value.split("\n"))):
                assert str(escape(line)) in html, (section["slot"], path, line)
    for asset in ASSETS.values():
        assert asset.url in html                                             # all 15 photos
    for value in ("+380443334455", "+380671230011", "hello@polaris.example", "https://linkedin.com/company/polaris-example",
                  "10:00–19:00", "За даними Google", "50.462200,30.519100", "50.4622° N"):
        assert value in html, value
    # pill, hero button, product cards x4, capabilities x3, statement, footer, call bar
    assert html.count('href="#contact"') >= 12


def test_every_text_field_is_inline_editable_in_the_editor(snap):
    html = page(snap, mode="editable").html
    edits = set(re.findall(r'data-ps-edit="([^"]+)"', html))
    images = set(re.findall(r'data-ps-img="([^"]+)"', html))
    for section in aurora_data.SECTIONS:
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
    data = aurora_data.spec(snap.ref.to_dict())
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
    for text in ("Додайте продукт або послуги", "Додайте переваги: що саме отримує клієнт", "Додайте можливості",
                 "Додайте текст заклику", "Додайте фото продукту, проєктів чи простору", "Додайте справжні відгуки",
                 "Додайте команду", "Додайте актуальні ціни", "Додайте умови співпраці", "Додайте фото першого екрана"):
        assert text in preview.html and text not in public.html, text
    assert 'class="ps-ph' not in public.html
    assert set(public.skipped) == {"showcase", "advantages", "capabilities", "statement", "gallery", "cases", "faq",
                                   "story", "team", "plans"}
    assert {"route", "contact", "contacts"} <= set(public.sections)          # the address / phones are worth showing
    assert "ag-hero--photo" not in public.html and "ag-hero--photo" in preview.html   # no photo: the glass alone


@pytest.mark.parametrize("section,key,marker", [("hero", "show_facts", 'class="ag-wrap ag-facts"'),
                                                ("contacts", "show_hours", "Графік роботи</h3>"),
                                                ("contacts", "show_map", "Відкрити на мапі"),
                                                ("contacts", "show_socials", '<ul class="ag-socials">'),
                                                ("route", "show_map", "Прокласти маршрут")])
def test_switches_of_sections_work(snap, section, key, marker):
    assert marker in page(snap).html
    data = aurora_data.spec(snap.ref.to_dict())
    next(s for s in data["sections"] if s["slot"] == section)["content"][key] = False
    assert marker not in page(snap, load(data)).html


def test_section_order_and_visibility_follow_the_spec(snap):
    data = aurora_data.spec(snap.ref.to_dict())
    by_slot = {s["slot"]: s for s in data["sections"]}
    by_slot["capabilities"]["order"], by_slot["showcase"]["order"] = 2, 3
    by_slot["gallery"]["visible"] = False
    by_slot["faq"]["in_nav"] = False
    html = page(snap, load(data)).html
    ids = re.findall(r'<section id="([^"]+)"', html)
    assert ids[:3] == ["hero", "capabilities", "showcase"] and "gallery" not in ids
    nav = re.search(r'<nav class="ag-nav".*?</nav>', html, re.S).group(0)
    assert 'href="#faq"' not in nav and 'href="#gallery"' not in nav and 'href="#capabilities"' in nav
    assert 'href="#statement"' not in nav                                     # a statement band is not a menu item
    assert 'class="ag-cue" href="#capabilities"' in html                       # «Далі» goes to the section after the hero


def test_layout_variants_follow_the_content(snap):
    html = main_of(page(snap).html)
    assert "ag-cards--n4" in html and "ag-prism--n4 ag-prism--lead" in html and "ag-orbit--scroll" in html
    assert html.count('role="tablist"') == 2 and html.count('role="tab"') == 6       # 3 capabilities + 3 price groups
    assert "ag-console--tabs" in html and 'data-count' in html and "ag-team--n3" in html
    data = aurora_data.spec(snap.ref.to_dict())
    by_slot = {s["slot"]: s for s in data["sections"]}
    by_slot["capabilities"]["content"]["items"] = by_slot["capabilities"]["content"]["items"][:1]
    by_slot["gallery"]["content"]["images"] = by_slot["gallery"]["content"]["images"][:2]
    by_slot["plans"]["content"]["items"] = by_slot["plans"]["content"]["items"][:2]   # one group
    by_slot["cases"]["content"]["items"] = by_slot["cases"]["content"]["items"][:1]
    by_slot["advantages"]["content"]["items"] = by_slot["advantages"]["content"]["items"][:2]
    few = main_of(page(snap, load(data)).html)
    assert "ag-console--tabs" not in few and "ag-orbit--scroll" not in few and "ag-prism--lead" not in few
    assert 'role="tablist"' not in few and "data-count" not in few and "data-prev" not in few   # no controls without a choice


# ---------- template settings change the page ----------

def test_palette_custom_colours_and_motion(snap):
    base = page(snap)
    assert "--accent:#6cf0c0" in base.css and "--x-aura:#2aa8ff" in base.css and 'data-intensity="normal"' in base.html
    assert re.search(r'<html[^>]+class="[^"]*\btheme-dark\b', base.html)
    pearl = snap.manifest()["palettes"]["pearl"]
    light = page(snap, rich(snap, theme={"palette": "pearl", "colors": pearl["colors"], "extra": pearl["extra"]}))
    assert re.search(r'<html[^>]+class="[^"]*\btheme-light\b', light.html) and "--x-aura:#c4b5fd" in light.css
    colours = {"background": "#fafafa", "surface": "#eeeeee", "text": "#111111", "muted": "#555555",
               "accent": "#123abc", "accent_2": "#654321", "line": "#dddddd"}
    custom = page(snap, rich(snap, theme={"palette": "custom", "colors": colours, "extra": {}},
                             motion={"enabled": False, "intensity": "expressive"}))
    assert "--accent:#123abc" in custom.css and "--x-aura" not in custom.css and 'data-intensity="expressive"' in custom.html
    assert re.search(r'<html[^>]+class="[^"]*\banim-off\b', custom.html)
    assert "--fs-h1:clamp(2.35rem, 5.8vw, 5.9rem)" in base.css and '"Unbounded Variable"' in base.css and '"Manrope Variable"' in base.css


def _scene(html):
    m = re.search(r'<section id="hero"[^>]*>', html).group(0)
    params = re.search(r"data-scene-params='([^']+)'", m)
    return m, json.loads(params.group(1).replace("&#34;", '"')) if params else None


def test_the_glass_scene_uses_build_2_its_parameters_and_the_poster(snap):
    tag, params = _scene(page(snap).html)
    assert 'data-scene="glass"' in tag
    assert f'data-scene-src="{ORIGIN}/demo-studio/library/vendor/three/0.187.1/files/ps-scenes.js"' in tag
    assert f'data-scene-poster="{ORIGIN}/demo-studio/library/template/aurora-glass/{VERSION}/images/glass-poster.webp"' in tag
    assert params == {"refraction": 0.6, "shimmer": 0.6, "speed": 0.35, "cursor_light": True, "quality": "auto",
                      "colors": ["#6cf0c0", "#8c6cff", "#eaf2f8"]}
    tuned = rich(snap, scene={"enabled": True, "quality": "low", "params": {"refraction": 0.2, "cursor_light": False}})
    _, params = _scene(page(snap, tuned).html)
    assert params["refraction"] == 0.2 and params["cursor_light"] is False and params["quality"] == "low"
    off = page(snap, rich(snap, scene={"enabled": False, "quality": "auto", "params": {}})).html
    assert "data-scene=" not in off and "glass-poster.webp" in off                      # the poster stays: the still frame
    for bad in ({"beam": 0.5}, {"refraction": 1.5}, {"cursor_light": 1}):
        with pytest.raises(Exception):
            rich(snap, scene={"enabled": True, "quality": "auto", "params": bad})
    export = page(snap, mode="export").html
    assert 'data-scene-src="assets/js/three-0.187.1-files-ps-scenes.js"' in export


def test_call_bar_has_call_and_contact_and_follows_the_setting(snap):
    html = page(snap).html
    bar = re.search(r'<div class="tpl-callbar ag-callbar">.*?</div>', html, re.S).group(0)
    assert 'href="tel:+380443334455"' in bar and 'href="#contact"' in bar
    off = page(snap, rich(snap, responsive={"mobile_menu": "drawer", "call_bar": False, "mobile_columns": 1, "reduce_decor": True})).html
    assert "ag-callbar" not in off


def test_a_business_without_contacts_renders_on_the_client_page(snap):
    data = aurora_data.spec(snap.ref.to_dict())
    data["business"].update(phones=[], emails=[], socials=[])
    for sec in data["sections"]:
        if sec["type"] in ("booking", "hero", "cta"):
            for k in ("primary", "secondary"):
                sec["content"][k] = {"kind": "none", "label": "", "target": ""}
            if sec["type"] == "booking":
                sec["content"]["note"] = ""
    spec = load(data)
    check_against(spec, snap.manifest())
    result = render2.render(snap, spec, mode="public", assets={}, origin=ORIGIN, now=NOW)
    assert result.html.startswith("<!doctype html>") and "contact" not in result.sections
    assert 'href="#contact"' not in result.html and "tel:" not in result.html            # no link to a skipped section


# ---------- exact reproduction ----------

MODES = ("preview", "editable", "public", "export")


@pytest.mark.parametrize("mode", MODES)
def test_golden_pages(snap, mode):
    """The pinned version renders byte-for-byte the same page (regenerate only on purpose)."""
    html = page(snap, mode=mode).html
    assert html == page(snap, mode=mode).html
    golden = (GOLDEN / f"{mode}.html").read_text(encoding="utf-8")
    assert html == golden, f"aurora-glass {VERSION} {mode} page changed: compare with tests/golden/aurora/{mode}.html"


def test_a_changed_package_file_is_refused(tmp_path):
    import shutil
    from app.services.template_library.errors import LibraryError
    root = tmp_path / "store"
    shutil.copytree(C.STORE_DIR, root)
    bundle = root / "shared" / "vendor" / "three" / "0.187.1" / "files" / "ps-scenes.js"
    bundle.write_bytes(bundle.read_bytes() + b"\n//changed\n")
    reg = Registry(root)
    usable = {e.key.label: e.usable for e in reg.entries.values()}
    assert not usable["vendor:three@0.187.1"] and not usable["engine:core@1.1.0"]
    assert not usable["template:aurora-glass@1.0.0"] and not usable["template:aurora-glass@1.1.0"]
    assert usable["template:noir-cinema@1.0.0"] and usable["template:clinic-pure@1.0.0"]    # build 1 is not affected
    with pytest.raises(LibraryError):
        reg.get_template("aurora-glass", VERSION)


# ---------- export, publication, library route, CSP ----------

def test_export_files_are_complete_with_build_2_only_and_every_reference_resolves(snap):
    result = page(snap, mode="export")
    files = {f.path: f for f in result.files}
    assert all(FILE_RE.match(p) for p in files)
    assert "assets/js/three-0.187.1-files-ps-scenes.js" in files and not any("0.187.0" in p for p in files)
    assert "assets/images/tpl-images-glass-poster.webp" in files
    assert len([p for p in files if p.startswith("assets/fonts/")]) == 6
    assert {"assets/licenses/unbounded-5.3.0-OFL.txt", "assets/licenses/manrope-5.3.0-OFL.txt", "assets/licenses/tpl-NOTICE.txt",
            "assets/licenses/core-1.1.0-LICENSE.txt", "assets/licenses/three-0.187.1-three.txt",
            "assets/licenses/three-0.187.1-NOTICE.txt"} <= set(files)
    html = result.html
    assert "/demo-studio/library/" not in html and "Content-Security-Policy" not in html
    refs = set(re.findall(r'(?:src|href|data-scene-src|data-scene-poster)="([^"#][^"]*)"', html))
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


def make_demo(client, name="Студія «Полярис»", **kw):
    lead = create_business(client, name, email="hello@polaris.example", **kw)
    response = client.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "aurora-glass"})
    assert response.status_code == 201, response.text
    return response.json()


def test_new_demo_from_the_real_library_gets_1_1_0_and_the_editor_catalog(real_library):
    app = real_library
    demo = make_demo(app)
    spec = detail(app, demo["id"])["site_spec"]
    assert spec["library"]["template"] == "aurora-glass" and spec["library"]["version"] == VERSION
    assert [s["title"] for s in spec["sections"]] == ["Головна", "Продукт і послуги", "Переваги", "Можливості", "Заклик", "Галерея",
                                                      "Кейси й відгуки", "Питання", "Співпраця", "Контакти"]
    assert spec["theme"]["palette"] == "borealis" and spec["theme"]["extra"] == {"aura": "#2aa8ff"}
    assert spec["scene"]["enabled"] is True and spec["motion"]["intensity"] == "normal" and spec["category"] == "tech_studio"
    catalog = app.get(f"{API}/demos/{demo['id']}/editor-catalog").json()["library"]
    assert catalog["version"] == VERSION and [p["key"] for p in catalog["palettes"]] == ["borealis", "indigo", "lagoon", "pearl"]
    assert catalog["scene"]["preset"] == "glass" and catalog["scene"]["params"]["cursor_light"]["label"]["uk"] == "Світло за курсором"
    assert catalog["optional_types"] == ["about", "team", "pricing", "location"] and catalog["required_slots"] == ["hero", "contact", "contacts"]
    added = app.post(f"{API}/spec/sections", json={"spec": spec, "type": "about", "after": None})
    assert added.status_code == 200 and added.json()["section_id"] == "story"
    story = next(s for s in added.json()["spec"]["sections"] if s["id"] == "story")
    assert story["title"] == "Про нас" and added.json()["spec"]["sections"][-1]["slot"] == "contacts"
    rows = app.get(f"{API}/library/templates").json()["items"]
    assert next(r for r in rows if r["id"] == "aurora-glass")["versions"] == ["1.0.0", VERSION]


def test_a_demo_pinned_to_1_0_0_keeps_rendering_with_1_0_0(real_library):
    app = real_library
    lead = create_business(app, "Студія «Аура»", email="hello@aura.example")
    demo = app.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "aurora-glass", "version": "1.0.0"})
    assert demo.status_code == 201, demo.text
    spec = detail(app, demo.json()["id"])["site_spec"]
    assert spec["library"]["version"] == "1.0.0" and spec["category"] in ("beauty_salon", "spa")
    html = app.post(f"{API}/demos/{demo.json()['id']}/preview", json={"spec": spec}).json()["html"]
    assert 'data-template="aurora-glass@1.0.0"' in html and "/template/aurora-glass/1.0.0/" in html


def test_full_demo_saves_reopens_and_publishes_on_the_public_server(real_library):
    app = real_library
    demo = make_demo(app)
    ids = {i: upload(app, demo["id"], aurora_data.photo(i, 300, 220), f"p{i}.jpg", "image/jpeg").json()["id"] for i in aurora_data.ASSET_IDS}
    ref = detail(app, demo["id"])["site_spec"]["library"]
    full = aurora_data.remap(aurora_data.spec(ref), ids)
    assert save(app, demo["id"], full, 1).status_code == 200
    first = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    again = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    assert first == again and f'data-template="aurora-glass@{VERSION}"' in first and 'data-scene="glass"' in first
    export = app.get(f"{API}/demos/{demo['id']}/export")
    names = zipfile.ZipFile(io.BytesIO(export.content)).namelist()
    assert any(n.endswith("assets/js/three-0.187.1-files-ps-scenes.js") for n in names) and not any("0.187.0" in n for n in names)
    assert sum(n.endswith(".woff2") for n in names) == 6 and sum("assets/images/" in n for n in names) >= 16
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
    lead = app.post("/api/crm/leads", json={"name": "Студія без контактів"}).json()
    demo = app.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "aurora-glass"}).json()
    token = app.post(f"{API}/demos/{demo['id']}/share").json()["url"].rstrip("/").rsplit("/", 1)[1]
    r = app.get(f"/p/{token}")
    assert r.status_code == 200 and f'data-template="aurora-glass@{VERSION}"' in r.text


def test_library_route_serves_aurora_files_with_safe_headers(real_library):
    app = real_library
    for version in ("1.0.0", VERSION):
        css = app.get(f"/demo-studio/library/template/aurora-glass/{version}/styles/aurora.css")
        assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
        assert css.headers["x-content-type-options"] == "nosniff" and "immutable" in css.headers["cache-control"]
    js = app.get("/demo-studio/library/vendor/three/0.187.1/files/ps-scenes.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    poster = app.get(f"/demo-studio/library/template/aurora-glass/{VERSION}/images/glass-poster.webp")
    assert poster.status_code == 200 and poster.headers["content-type"] == "image/webp"
    font = app.get("/demo-studio/library/font/manrope/5.3.0/files/manrope-cyrillic-wght-normal.woff2")
    assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
    for bad in (f"/demo-studio/library/template/aurora-glass/{VERSION}/template.json",
                f"/demo-studio/library/template/aurora-glass/{VERSION}/sections/hero.html",
                f"/demo-studio/library/template/aurora-glass/{VERSION}/components/macros.html",
                "/demo-studio/library/template/aurora-glass/1.2.0/styles/aurora.css",
                "/demo-studio/library/vendor/three/0.187.2/files/ps-scenes.js",
                "/demo-studio/library/font/manrope/5.3.1/files/manrope-cyrillic-wght-normal.woff2"):
        assert app.get(bad).status_code == 404, bad


def test_page_csp_allows_only_the_library_route(snap):
    csp = page(snap, mode="preview").csp
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp and "connect-src" not in csp and "*" not in csp
    sources = {s for s in csp.replace(";", " ").split() if s.startswith("http")}
    assert sources <= {f"{ORIGIN}/demo-studio/library/", ORIGIN}
    assert "font-src http://testserver/demo-studio/library/;" in csp and "img-src 'self' http://testserver/demo-studio/library/ data:" in csp
    degraded = render2.render(snap, rich(snap), mode="public", assets=ASSETS, origin=None, now=NOW)
    assert "/demo-studio/library/" not in degraded.html and "data-scene=" not in degraded.html   # no trusted origin: no files
    assert 'class="ag-hero__title"' in degraded.html


def write_golden(snap_) -> None:
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for mode in MODES:
        (GOLDEN / f"{mode}.html").write_text(page(snap_, mode=mode).html, encoding="utf-8", newline="\n")
    print("written", VERSION, ", ".join(MODES))


if __name__ == "__main__" and "--write" in sys.argv:
    write_golden(snapshot(Registry(), VERSION))
