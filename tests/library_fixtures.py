"""Test packages of the template library, written into a temporary store (never the real one).

build_store(root) creates: engine core 1.0.0 (requires vendor three 0.187.0), vendor three
0.187.0 (a stand-in file, not the real library), fonts test-serif / test-sans 1.0.0, template
test-template 1.0.0 and 1.1.0 (released, with a 3D scene) and other-template 2.0.0 (draft),
then records the released packages in the lock exactly like `release` does.
"""
import json
from pathlib import Path

from app.services.template_library import constants as C
from app.services.template_library.checksums import sha256
from tests.demo_data import png

ROLES = {**C.TEMPLATE_FOLDERS, **C.SHARED_FOLDERS}
WOFF2 = b"wOF2" + bytes(range(60))
COVERAGE = "AaZz АаЯя ҐґЄєІіЇї ʼ ’ «» — № ₴"
COLORS = {"background": "#0b0908", "surface": "#15110e", "text": "#f3ece4", "muted": "#a39684",
          "accent": "#e0a458", "accent_2": "#7a2e1f", "line": "#2a221c"}


def write_package(folder: Path, manifest: dict, files: dict, manifest_name: str) -> dict:
    """Write files and a manifest whose "files" block matches them."""
    folder.mkdir(parents=True, exist_ok=True)
    entries = {}
    for rel, data in files.items():
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entries[rel] = {"sha256": sha256(data), "size": len(data), "role": ROLES[rel.split("/")[0]]}
    raw = {**manifest, "files": entries}
    (folder / manifest_name).write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    return raw


def reseal(folder: Path, mutate=None) -> dict:
    """Change a manifest (mutate(raw)) and recompute its "files" from the folder."""
    name = C.TEMPLATE_MANIFEST if (folder / C.TEMPLATE_MANIFEST).exists() else C.SHARED_MANIFEST
    raw = json.loads((folder / name).read_text(encoding="utf-8"))
    if mutate:
        mutate(raw)
    files = {p.relative_to(folder).as_posix(): p.read_bytes()
             for p in sorted(folder.rglob("*")) if p.is_file() and p.name != name}
    raw["files"] = {rel: {"sha256": sha256(d), "size": len(d), "role": ROLES.get(rel.split("/")[0], "render")}
                    for rel, d in files.items()}
    (folder / name).write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    return raw


def shared(root: Path, kind: str, package_id: str, version: str, files: dict, **fields) -> dict:
    manifest = {"format": C.SHARED_FORMAT, "kind": kind, "id": package_id, "version": version,
                "status": fields.pop("status", "released"), "title": f"Test {kind} {package_id}",
                **fields}
    return write_package(root / "shared" / C.SHARED_DIRS[kind] / package_id / version, manifest, files, C.SHARED_MANIFEST)


def template_manifest(template_id: str, version: str, status: str = "released") -> dict:
    return {
        "format": C.TEMPLATE_FORMAT, "id": template_id, "version": version, "status": status,
        "title": {"uk": "Тестовий шаблон", "en": "Test template"},
        "tagline": {"uk": "Перевірка бібліотеки", "en": "Library check"},
        "description": {"uk": "Шаблон лише для тестів бібліотеки.", "en": "A template for library tests only."},
        "categories": ["restaurant", "cafe"], "tags": ["dark", "cinematic"],
        "compat": {"library_format": 1, "spec": 2},
        "dependencies": [{"kind": "engine", "id": "core", "version": "1.0.0"},
                         {"kind": "font", "id": "test-serif", "version": "1.0.0"},
                         {"kind": "font", "id": "test-sans", "version": "1.0.0"}],
        "sections": [
            {"slot": "hero", "type": "hero", "variant": "fullbleed", "template": "sections/hero.html",
             "required": True, "text_limits": {"title": 60}},
            {"slot": "menu", "type": "menu", "variant": "filmstrip", "template": "sections/menu.html", "max_items": 40}],
        "optional_sections": [{"slot": "faq", "type": "faq", "variant": "accordion", "template": "sections/faq.html"}],
        "styles": ["styles/main.css"], "scripts": ["scripts/template.js"],
        "palettes": {"ember": {"label": {"uk": "Жар", "en": "Ember"}, "mood": "dark", "colors": COLORS},
                     "silver": {"label": {"uk": "Срібний екран", "en": "Silver screen"}, "mood": "dark",
                                "colors": {**COLORS, "accent": "#d9d9d9"}, "extra": {"grain": "#ffffff"}}},
        "default_palette": "ember",
        "typography": {"heading": {"font": "test-serif", "weights": [300, 500], "italic": True},
                       "body": {"font": "test-sans", "weights": [400, 600]},
                       "scale": {"h1": "clamp(2.5rem, 6vw, 6rem)", "body": "1rem"}},
        "motion": {"preset": "cinematic", "intensities": ["subtle", "normal", "expressive"],
                   "files": ["animations/reveal.css", "animations/fallback.js"]},
        "scene": {"preset": "smoke", "slot": "hero", "poster": "images/poster.png",
                  "params": {"density": {"min": 0, "max": 1, "default": 0.6},
                             "interactive": {"kind": "bool", "default": True}}},
        "art": ["grain"],
        "previews": {"cover": "previews/cover.png"},
        "licenses": [{"paths": ["images/poster.png", "previews/cover.png"], "license": "generated",
                      "author": "PROSPECT STUDIO (тест)"}],
    }


def template_files(marker: str) -> dict:
    """A technical fixture (not a design): real Jinja sections that use the renderer's helpers —
    inline editing (ed / ep / ea), buttons (action), placeholders and package images."""
    hero = ('<div class="t-hero__inner">{% if c.eyebrow %}<p class="t-eyebrow"{{ ed(c, "eyebrow") }}>{{ c.eyebrow }}</p>{% endif %}'
            '<h1 class="t-title"{{ ed(c, "title") }}>{{ c.title }}</h1>'
            '{% if c.subtitle %}<div class="t-sub"{{ ed(c, "subtitle") }}>{{ c.subtitle|paras }}</div>'
            '{% elif preview %}<p class="ps-ph"{{ ep(s, "subtitle") }}>{{ placeholder(s, "subtitle") }}</p>{% endif %}'
            '{% set a = action(c.primary) %}{% if a and a.href %}<a class="t-btn" href="{{ a.href }}"{{ ea(c.primary) }}>{{ a.label }}</a>'
            '{% elif a and a.missing %}<p class="ps-ph">{{ a.missing }}</p>{% endif %}'
            '{% set photo = image(c.image) %}{% if photo %}<img class="t-photo" src="{{ photo.url }}" alt=""{{ ei(c, "image") }}>{% endif %}'
            '{% set poster = lib_image("images/poster.png") %}{% if poster %}<img class="t-poster" src="{{ poster }}" alt="" width="8" height="5">{% endif %}'
            '</div>\n')
    menu = ('<div class="t-menu">{% if c.heading %}<h2{{ ed(c, "heading") }}>{{ c.heading }}</h2>{% endif %}'
            '{% if c.items %}<ul>{% for i in c.items %}<li><span{{ ed(i, "name") }}>{{ i.name }}</span>'
            '{% if i.price %} <b{{ ed(i, "price") }}>{{ i.price }}</b>{% endif %}</li>{% endfor %}</ul>'
            '{% elif preview %}<p class="ps-ph"{{ ep(s, "items") }}>{{ placeholder(s, "items") }}</p>{% endif %}</div>\n')
    faq = ('<div class="t-faq">{% for i in c.items %}<details><summary{{ ed(i, "question") }}>{{ i.question }}</summary>'
           '<div{{ ed(i, "answer") }}>{{ i.answer|paras }}</div></details>{% else %}{% if preview %}'
           '<p class="ps-ph"{{ ep(s, "items") }}>{{ placeholder(s, "items") }}</p>{% endif %}{% endfor %}</div>\n')
    return {
        "sections/hero.html": hero.encode(),
        "sections/menu.html": menu.encode(),
        "sections/faq.html": faq.encode(),
        "styles/main.css": f".slot-hero{{min-height:60vh;background:var(--bg);color:var(--text);font-family:var(--font-h)}} /* {marker} */\n".encode(),
        "scripts/template.js": b'(function () { "use strict"; window.PSTemplate = { ready: true }; })();\n',
        "animations/reveal.css": b"@supports (animation-timeline: view()) { .rv { animation: rv linear both; "
                                 b"animation-timeline: view(); } }\n@keyframes rv { from { opacity: .2 } to { opacity: 1 } }\n",
        "animations/fallback.js": b'(function () { "use strict"; /* JS fallback: --p from scroll */ })();\n',
        "images/poster.png": png(8, 5),
        "previews/cover.png": png(16, 9),
    }


def template(root: Path, template_id: str = "test-template", version: str = "1.0.0", status: str = "released",
             marker: str = "v1") -> dict:
    return write_package(root / "templates" / template_id / version, template_manifest(template_id, version, status),
                         template_files(marker), C.TEMPLATE_MANIFEST)


def build_store(root: Path) -> Path:
    from app.services.template_library.__main__ import release
    from app.services.template_library.registry import Registry
    root.mkdir(parents=True, exist_ok=True)
    shared(root, "vendor", "three", "0.187.0", {
        "files/three-test.js": b'(function () { window.THREE = { REVISION: "187" }; var ns = "http://www.w3.org/1999/xhtml"; })();\n',
        "licenses/three.txt": b"The MIT License (test copy)\n"},
        license="MIT", license_file="licenses/three.txt", source="npm:three@0.187.0 (test stand-in)",
        upstream_version="0.187.0", entry=["files/three-test.js"], global_name="THREE")
    shared(root, "engine", "core", "1.0.0", {
        "files/engine.css": b"@media (prefers-reduced-motion: reduce) { * { animation: none !important } }\n",
        "files/motion.js": b'(function () { "use strict"; window.PSMotion = { register: function () {} }; })();\n',
        "files/scene-loader.js": b'(function () { "use strict"; /* loads vendor three lazily */ })();\n',
        "licenses/LICENSE.txt": b"PROSPECT STUDIO engine (test)\n"},
        license="own", license_file="licenses/LICENSE.txt", source="PROSPECT STUDIO",
        entry=["files/engine.css", "files/motion.js", "files/scene-loader.js"],
        requires=[{"kind": "vendor", "id": "three", "version": "0.187.0"}])
    for font_id, family in (("test-serif", "Test Serif"), ("test-sans", "Test Sans")):
        shared(root, "font", font_id, "1.0.0", {
            f"files/{font_id}-latin.woff2": WOFF2, f"files/{font_id}-cyrillic.woff2": WOFF2 + b"cyr",
            f"files/{font_id}-cyrillic-ext.woff2": WOFF2 + b"ext", "licenses/OFL.txt": b"SIL Open Font License 1.1 (test)\n"},
            license="OFL-1.1", license_file="licenses/OFL.txt", source=f"npm:@fontsource-variable/{font_id}@5.3.0 (test)",
            font={"family": family, "subsets": ["latin", "cyrillic", "cyrillic-ext"], "coverage": COVERAGE,
                  "verified_by": "tools/fontcheck.mjs (test)"})
    template(root, version="1.0.0", marker="v1")
    template(root, version="1.1.0", marker="v1.1")
    template(root, "other-template", "2.0.0", status="draft", marker="draft")
    release(Registry(root))
    return root
