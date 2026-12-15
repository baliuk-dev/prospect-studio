"""Demo Studio 2.0, stage 4: noir-cinema 1.0.0 — the first real template of the library — and
the packages it needs (engine core 1.0.0, Three.js 0.187.0 bundle, Cormorant / Commissioner
5.3.0), read from the app's REAL store (released and locked).

Covered: the store and its lock, licences and sources, the bundle (version, no network / eval),
fonts (Ukrainian coverage, faces), every field the editor offers is on the page (and inline
editable), placeholders only in the editor, every template setting changes the page, exact
reproduction (golden HTML of all four modes), the ZIP / publication files and the public
server, the library route and the page CSP. Browser checks (real WebGL, fonts, animations,
mobile, file://): _tools/noir_browser.mjs.
Regenerate the golden pages only on purpose: python -B -m tests.test_noir_cinema --write
"""
import json
import re
import sys
import zipfile
import io
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from markupsafe import escape

from app.core.config import get_settings
from app.public_server.config import PublicConfig
from app.public_server.layout import FILE_RE, read_manifest
from app.public_server.server import CSP as PUBLIC_CSP, create_app as create_public_app
from app.services.demo_studio.renderer import AssetRef
from app.services.demo_studio.sections import SECTION_TYPES
from app.services.demo_studio2 import library, render2
from app.services.demo_studio2.spec2 import check_against, load
from app.services.template_library import constants as C
from app.services.template_library.registry import Registry
from app.services.template_library.snapshot import TemplateRef, take
from tests import noir_data
from tests.demo_data import create_business, detail, save, upload

API = "/api/demo-studio"
GOLDEN = Path(__file__).parent / "golden" / "noir"
TOOLS = Path(__file__).resolve().parents[1] / "scripts" / "library"
NOW = datetime(2026, 11, 9, tzinfo=timezone.utc)
ORIGIN = "http://testserver"
ASSETS = {i: AssetRef(url=f"{ORIGIN}/api/demo-studio/assets/{i}/file", width=1200, height=900) for i in noir_data.ASSET_IDS}
# Fields shown on the page but not inline-editable in the preview (edited in the section form):
# menu groups are the tab buttons, gallery alt texts are attributes.
NOT_INLINE = {("menu", "group"), ("gallery", "alt")}


@pytest.fixture(scope="module")
def registry():
    return Registry()                       # the app's real store


@pytest.fixture(scope="module")
def snap(registry):
    entry = registry.get_template("noir-cinema", "1.0.0")
    return take(registry, TemplateRef("noir-cinema", "1.0.0", entry.package_hash))


def ref_of(snap) -> dict:
    return snap.ref.to_dict()


def rich(snap, **over):
    spec = load(noir_data.spec(ref_of(snap), **over))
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

def test_store_has_noir_cinema_and_its_packages_released_and_locked(registry):
    assert registry.problems == {}
    labels = {e.key.label for e in registry.entries.values()}
    assert labels >= {"engine:core@1.0.0", "font:commissioner@5.3.0", "font:cormorant@5.3.0",
                      "template:noir-cinema@1.0.0", "vendor:three@0.187.0"}               # + clinic-pure (stage 5)
    assert all(e.usable and e.status == "released" for e in registry.entries.values())
    lock = json.loads((C.STORE_DIR / C.LOCK_FILE).read_text(encoding="utf-8"))["packages"]
    assert {label: rec["render"] for label, rec in lock.items()} == {e.key.label: e.package_hash for e in registry.entries.values()}
    # stage 6 added aurora-glass with vendor three 0.187.1 / engine core 1.1.0: noir keeps build 1
    noir = registry.get_template("noir-cinema", "1.0.0").manifest
    assert [(d.kind, d.id, d.version) for d in noir.dependencies if d.kind == "engine"] == [("engine", "core", "1.0.0")]


def test_template_manifest(snap):
    m = snap.manifest()
    assert m["categories"] == ["restaurant", "cafe", "bar", "coffee_shop"]
    assert list(m["palettes"]) == ["ember", "absinthe", "bordeaux", "silver_screen"] and m["default_palette"] == "ember"
    assert [d["id"] for d in m["dependencies"]] == ["core", "cormorant", "commissioner"]
    assert [s["slot"] for s in m["sections"]] == ["hero", "story", "programme", "reel", "critics", "ticket", "credits"]
    assert [s["slot"] for s in m["optional_sections"]] == ["questions", "location"]
    assert {s["slot"] for s in m["sections"] if s.get("required")} == {"hero", "ticket", "credits"}
    scene = m["scene"]
    assert scene["preset"] == "projector" and scene["slot"] == "hero"
    assert all(p["label"]["uk"] and p["label"]["en"] for p in scene["params"].values())
    assert not m.get("external") and not m.get("libraries")                     # no CDN, no GSAP


def test_licences_and_sources_are_recorded(snap):
    m = snap.manifest()
    files = set(m["files"])
    covered = {p for entry in m["licenses"] for p in entry["paths"]}
    assert {f for f in files if f.endswith((".webp", ".png", ".jpg", ".svg", ".glb", ".woff2"))} <= covered
    assert {e["license"] for e in m["licenses"]} == {"generated", "own"}
    assert "licenses/NOTICE.txt" in files and all(not f.startswith(("models/", "previews/")) for f in files)
    _, three = shared_manifest("vendor", "three", "0.187.0")
    lock = npm_integrity("three")
    assert three["license"] == "MIT" and three["upstream_version"] == lock["version"] == "0.187.0"
    assert lock["integrity"] in three["source"] and three["global_name"] == "PSScenes"
    for font in ("cormorant", "commissioner"):
        _, raw = shared_manifest("font", font, "5.3.0")
        dep = npm_integrity(f"@fontsource-variable/{font}")
        assert raw["license"] == "OFL-1.1" and dep["integrity"] in raw["source"] and dep["version"] == "5.3.0"


def test_three_bundle_is_the_pinned_version_and_has_no_network_code():
    folder, raw = shared_manifest("vendor", "three", "0.187.0")
    code = (folder / "files" / "ps-scenes.js").read_text(encoding="utf-8")
    assert 'REVISION="187"' in code.replace(" ", "") or '"187"' in code
    assert "window.PSScenes" in code or "PSScenes=" in code.replace(" ", "")
    for pattern in (r"\beval\(", r"new Function\b", r"importScripts", r"\bfetch\(", r"XMLHttpRequest", r"WebSocket",
                    r"\bWorker\(", r"sendBeacon"):
        assert not re.search(pattern, code), pattern
    assert set(re.findall(r"https?://[^\s\"'`)\\]+", code)) == {"http://www.w3.org/1999/xhtml"}
    assert "Copyright" in (folder / "licenses" / "three.txt").read_text(encoding="utf-8")
    _, engine = shared_manifest("engine", "core", "1.0.0")
    assert engine["requires"] == [{"kind": "vendor", "id": "three", "version": "0.187.0"}]


@pytest.mark.parametrize("font,family,styles", [("cormorant", "Cormorant Variable", {"normal", "italic"}),
                                                ("commissioner", "Commissioner Variable", {"normal"})])
def test_fonts_cover_ukrainian_and_declare_every_face(font, family, styles):
    folder, raw = shared_manifest("font", font, "5.3.0")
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


# ---------- every field on the page ----------

def _texts(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in ("kind", "target"):
                yield from _texts(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _texts(v, path + (i,))
    elif isinstance(node, str) and node:
        yield path, node


def test_every_filled_field_is_on_the_client_page(snap):
    html = page(snap).html
    for section in noir_data.SECTIONS:
        for path, value in _texts(section["content"]):
            for line in filter(None, (x.strip() for x in value.split("\n"))):
                assert str(escape(line)) in html, (section["slot"], path, line)
    for asset in ASSETS.values():
        assert asset.url in html                                             # all 8 photos (hero, story x2, dish, reel x3, location)
    biz = noir_data.BUSINESS
    for value in ("+380441234567", "+380671112233", "hello@lumiere.example", "https://instagram.com/lumiere.example",
                  "https://t.me/lumiere_example", "12:00–01:00", "За даними Google", "50.450100,30.513400"):
        assert value in html, value
    assert html.count('href="tel:+380441234567"') >= 4                       # hero facts, button, ticket, credits, call bar
    assert 'href="#ticket"' in html and str(escape(biz["name"])) in html


def test_every_text_field_is_inline_editable_in_the_editor(snap):
    html = page(snap, mode="editable").html
    edits = set(re.findall(r'data-ps-edit="([^"]+)"', html))
    images = set(re.findall(r'data-ps-img="([^"]+)"', html))
    for section in noir_data.SECTIONS:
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


def test_placeholders_only_in_the_editor_and_empty_sections_skipped_on_the_client_page(snap):
    data = noir_data.spec(ref_of(snap))
    for s in data["sections"]:
        if s["slot"] not in ("hero", "credits"):
            s["content"] = {k: ([] if isinstance(v, list) else None if k.startswith("image") else
                                {"kind": "none", "label": "", "target": ""} if isinstance(v, dict) else
                                v if isinstance(v, bool) else "") for k, v in s["content"].items()}
    spec = load(data)
    check_against(spec, snap.manifest())
    preview = render2.render(snap, spec, mode="preview", assets={}, origin=ORIGIN, now=NOW)
    public = render2.render(snap, spec, mode="public", assets={}, origin=ORIGIN, now=NOW)
    for text in ("Заповніть меню", "Додайте фотографії", "Додайте справжні відгуки", "Додайте умови запису"):
        assert text in preview.html and text not in public.html
    assert 'class="ps-ph' not in public.html
    assert set(public.skipped) == {"story", "programme", "reel", "critics", "questions"}
    assert "location" in public.sections                                     # the address alone is worth showing
    assert "ticket" in public.sections                                       # phones: booking still has a way to book


@pytest.mark.parametrize("section,key,marker", [("hero", "show_facts", 'class="nc-stub"'),
                                                ("credits", "show_hours", "<dt>Сеанси</dt>"),
                                                ("credits", "show_map", "Відкрити на мапі"),
                                                ("credits", "show_socials", "nc-socials"),
                                                ("location", "show_map", "Прокласти маршрут")])
def test_switches_of_sections_work(snap, section, key, marker):
    assert marker in page(snap).html
    data = noir_data.spec(ref_of(snap))
    next(s for s in data["sections"] if s["slot"] == section)["content"][key] = False
    assert marker not in page(snap, load(data)).html


def test_section_order_and_visibility_follow_the_spec(snap):
    data = noir_data.spec(ref_of(snap))
    by_slot = {s["slot"]: s for s in data["sections"]}
    by_slot["critics"]["order"], by_slot["story"]["order"] = 2, 4
    by_slot["reel"]["visible"] = False
    by_slot["questions"]["in_nav"] = False
    html = page(snap, load(data)).html
    ids = re.findall(r'<section id="([^"]+)"', html)
    assert ids == ["hero", "critics", "programme", "story", "ticket", "credits", "questions", "location"]
    nav = re.search(r'<nav class="nc-nav".*?</nav>', html, re.S).group(0)
    assert 'href="#questions"' not in nav and 'href="#reel"' not in nav and 'href="#critics"' in nav


# ---------- template settings change the page ----------

def test_palette_custom_colours_motion_and_scene_settings(snap):
    base = page(snap).html
    assert "--accent:#e2a85c" in base and 'data-intensity="normal"' in base
    assert not re.search(r'<html[^>]+class="[^"]*anim-off', base)
    params = json.loads(re.search(r"data-scene-params='([^']+)'", base).group(1).replace("&#34;", '"'))
    assert params == {"beam": 0.75, "dust": 0.6, "speed": 0.4, "sweep": True, "quality": "auto",
                      "colors": ["#e2a85c", "#8e2f1d", "#f1e8dc"]}
    colours = {"background": "#101010", "surface": "#202020", "text": "#fafafa", "muted": "#999999",
               "accent": "#123abc", "accent_2": "#654321", "line": "#333333"}
    custom = page(snap, rich(snap, theme={"palette": "custom", "colors": colours, "extra": {}},
                             motion={"enabled": False, "intensity": "subtle"},
                             scene={"enabled": True, "quality": "low", "params": {"beam": 0.3, "sweep": False}})).html
    assert "--accent:#123abc" in custom and "--bg:#101010" in custom and 'data-intensity="subtle"' in custom
    assert re.search(r'<html[^>]+class="[^"]*\banim-off\b', custom)
    params = json.loads(re.search(r"data-scene-params='([^']+)'", custom).group(1).replace("&#34;", '"'))
    assert params["beam"] == 0.3 and params["sweep"] is False and params["quality"] == "low" and params["colors"][0] == "#123abc"
    off = page(snap, rich(snap, scene={"enabled": False, "quality": "auto", "params": {}})).html
    assert "data-scene=" not in off and "projector-poster.webp" in off       # the poster stays
    fonts = page(snap).css
    assert "--fs-h1:clamp(3rem, 9vw, 9.5rem)" in fonts and '"Cormorant Variable"' in fonts and '"Commissioner Variable"' in fonts


def test_call_bar_follows_the_setting(snap):
    assert '<a class="tpl-callbar" href="tel:+380441234567">' in page(snap).html
    off = page(snap, rich(snap, responsive={"mobile_menu": "drawer", "call_bar": False, "mobile_columns": 1, "reduce_decor": True})).html
    assert "tpl-callbar" not in off.split("</main>")[1]


# ---------- exact reproduction ----------

MODES = ("preview", "editable", "public", "export")


@pytest.mark.parametrize("mode", MODES)
def test_golden_pages(snap, mode):
    """The pinned version renders byte-for-byte the same page (regenerate only on purpose)."""
    html = page(snap, mode=mode).html
    assert html == page(snap, mode=mode).html
    golden = (GOLDEN / f"{mode}.html").read_text(encoding="utf-8")
    assert html == golden, f"noir-cinema {mode} page changed: compare with tests/golden/noir/{mode}.html"


def test_a_changed_package_file_is_refused(tmp_path):
    import shutil
    from app.services.template_library.errors import LibraryError
    root = tmp_path / "store"
    shutil.copytree(C.STORE_DIR, root)
    css = root / "templates" / "noir-cinema" / "1.0.0" / "styles" / "noir.css"
    css.write_text(css.read_text(encoding="utf-8") + "\n/* changed */\n", encoding="utf-8")
    reg = Registry(root)
    entry = next(e for e in reg.entries.values() if e.key.label == "template:noir-cinema@1.0.0")   # stage 5: two templates
    assert not entry.usable
    with pytest.raises(LibraryError):
        reg.get_template("noir-cinema", "1.0.0")


# ---------- export, publication, library route, CSP ----------

def test_export_files_are_complete_and_every_reference_resolves(snap):
    result = page(snap, mode="export")
    files = {f.path: f for f in result.files}
    assert all(FILE_RE.match(p) for p in files)
    assert "assets/js/three-0.187.0-files-ps-scenes.js" in files and "assets/images/tpl-images-projector-poster.webp" in files
    assert len([p for p in files if p.startswith("assets/fonts/")]) == 9
    assert {"assets/licenses/three-0.187.0-three.txt", "assets/licenses/cormorant-5.3.0-OFL.txt",
            "assets/licenses/commissioner-5.3.0-OFL.txt", "assets/licenses/tpl-NOTICE.txt",
            "assets/licenses/core-1.0.0-LICENSE.txt"} <= set(files)
    html = result.html
    assert "/demo-studio/library/" not in html and "Content-Security-Policy" not in html
    refs = set(re.findall(r'(?:src|href|data-scene-src|data-scene-poster)="([^"#][^"]*)"', html))
    local = {r for r in refs if not r.startswith(("tel:", "mailto:", "https://"))}
    known = set(files) | {"assets/css/style.css", "assets/js/main.js"} | {f"assets/images/{i}" for i in ()}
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


def make_demo(client):
    lead = create_business(client, "Сінематека «Люм'єр»", email="hello@lumiere.example")
    response = client.post(f"{API}/library/demos", json={"business_id": lead["id"], "template": "noir-cinema"})
    assert response.status_code == 201, response.text
    return response.json()


def test_new_demo_from_the_real_library_and_the_editor_catalog(real_library):
    app = real_library
    demo = make_demo(app)
    spec = detail(app, demo["id"])["site_spec"]
    assert spec["library"]["template"] == "noir-cinema" and spec["library"]["version"] == "1.0.2"
    assert [s["slot"] for s in spec["sections"]] == ["hero", "story", "programme", "reel", "critics", "ticket", "credits"]
    assert spec["theme"]["palette"] == "ember" and spec["scene"]["enabled"] is True
    assert spec["sections"][2]["content"].get("items", []) == [] and spec["sections"][3]["content"].get("images", []) == []
    catalog = app.get(f"{API}/demos/{demo['id']}/editor-catalog").json()["library"]
    assert [p["key"] for p in catalog["palettes"]] == ["ember", "absinthe", "bordeaux", "silver_screen"]
    assert catalog["scene"]["params"]["beam"]["label"]["uk"] == "Яскравість променя"
    assert catalog["optional_types"] == ["faq", "location"] and catalog["required_slots"] == ["hero", "ticket", "credits"]
    added = app.post(f"{API}/spec/sections", json={"spec": spec, "type": "faq", "after": None})
    assert added.status_code == 200 and added.json()["section_id"] == "questions"


def test_full_demo_saves_reopens_and_publishes_on_the_public_server(real_library):
    app = real_library
    demo = make_demo(app)
    ids = {i: upload(app, demo["id"], noir_data.photo(i, 320, 240), f"p{i}.jpg", "image/jpeg").json()["id"] for i in noir_data.ASSET_IDS}
    ref = detail(app, demo["id"])["site_spec"]["library"]
    full = noir_data.remap(noir_data.spec(ref), ids)
    assert save(app, demo["id"], full, 1).status_code == 200
    first = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    again = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": detail(app, demo["id"])["site_spec"]}).json()["html"]
    assert first == again and 'data-template="noir-cinema@1.0.2"' in first
    export = app.get(f"{API}/demos/{demo['id']}/export")
    names = zipfile.ZipFile(io.BytesIO(export.content)).namelist()
    assert any(n.endswith("assets/js/three-0.187.0-files-ps-scenes.js") for n in names)
    assert sum(n.endswith(".woff2") for n in names) == 9 and sum("assets/images/" in n for n in names) >= 9
    published = app.post(f"{API}/demos/{demo['id']}/publication")
    assert published.status_code == 200, published.text
    token = published.json()["url"].rstrip("/").rsplit("/", 1)[1]
    root = get_settings().effective_public_site_dir
    assert str(get_settings().storage_dir) in str(root)                       # temporary, never real sites
    manifest = read_manifest(root / "sites" / token)
    with TestClient(create_public_app(PublicConfig(site_dir=root)), base_url="http://demo.test") as public:
        index = public.get(f"/d/{token}/")
        assert index.status_code == 200 and index.headers["content-security-policy"] == PUBLIC_CSP
        assert "connect-src" not in PUBLIC_CSP and "unsafe" not in PUBLIC_CSP     # the public policy is not relaxed
        types = {}
        types["html"] = index.headers["content-type"].split(";")[0]
        for path in manifest["files"]:
            if path == "index.html":
                continue
            r = public.get(f"/d/{token}/{path}")
            assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff", path
            types[path.rsplit(".", 1)[1]] = r.headers["content-type"].split(";")[0]
        assert types == {"html": "text/html", "css": "text/css", "js": "text/javascript", "woff2": "font/woff2",
                         "webp": "image/webp", "jpg": "image/jpeg", "txt": "text/plain"}


def test_library_route_serves_noir_files_with_safe_headers(real_library):
    app = real_library
    js = app.get("/demo-studio/library/vendor/three/0.187.0/files/ps-scenes.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert js.headers["x-content-type-options"] == "nosniff" and "immutable" in js.headers["cache-control"]
    font = app.get("/demo-studio/library/font/cormorant/5.3.0/files/cormorant-cyrillic-wght-italic.woff2")
    assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
    poster = app.get("/demo-studio/library/template/noir-cinema/1.0.0/images/projector-poster.webp")
    assert poster.status_code == 200 and poster.headers["content-type"] == "image/webp"
    for bad in ("/demo-studio/library/template/noir-cinema/1.0.0/template.json",
                "/demo-studio/library/template/noir-cinema/1.0.0/sections/hero.html",
                "/demo-studio/library/vendor/three/0.186.0/files/ps-scenes.js",
                "/demo-studio/library/template/noir-cinema/1.0.0/%2e%2e/%2e%2e/../library.lock.json"):
        assert app.get(bad).status_code == 404, bad


def test_page_csp_allows_only_the_library_route(snap):
    result = page(snap, mode="preview")
    csp = result.csp
    assert "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp and "connect-src" not in csp and "*" not in csp
    sources = {s for s in csp.replace(";", " ").split() if s.startswith("http")}
    assert sources == {f"{ORIGIN}/demo-studio/library/", ORIGIN} or sources == {f"{ORIGIN}/demo-studio/library/"}
    assert "font-src http://testserver/demo-studio/library/;" in csp
    degraded = render2.render(snap, rich(snap), mode="public", assets=ASSETS, origin=None, now=NOW)
    assert "/demo-studio/library/" not in degraded.html and "data-scene=" not in degraded.html   # no trusted origin: no files


def write_golden(snapshot) -> None:
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for mode in MODES:
        (GOLDEN / f"{mode}.html").write_text(page(snapshot, mode=mode).html, encoding="utf-8", newline="\n")
    print("written", ", ".join(MODES))


if __name__ == "__main__" and "--write" in sys.argv:
    reg = Registry()
    write_golden(take(reg, TemplateRef("noir-cinema", "1.0.0", reg.get_template("noir-cinema", "1.0.0").package_hash)))
