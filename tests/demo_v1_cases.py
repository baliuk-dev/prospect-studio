"""Demo Studio 2.0, stage 1: the frozen reference of the OLD (v1) Demo Studio.

Representative v1 demos are built here without a database and rendered by the unchanged
v1 renderer; the results are compared with the golden files in tests/golden/demo_v1/.
Everything dynamic is fixed (generation time, footer year, image URLs, origin), so a
difference always means the v1 output changed.

Cases
  gen:<snapshot>:<design>:<template>   generator output for each of the 4 designs x 10
                                       category templates, with full and with bare
                                       business data (what a new old demo looks like)
  pal:<design>:<palette>               every palette of every design
  rich:<design>:<k>                    hand-filled demos: all 14 section types in every
                                       layout variant, every action kind, background,
                                       alignment, width, spacing, column count, effect,
                                       hover and component / responsive option
Modes per case: preview, preview + visual editing, public, export.

Regenerating the golden files is a deliberate act (never done by the tests):
    python -m tests.demo_v1_cases --write
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.services.demo_studio import generator, renderer, sections as sec, spec as spec_mod
from app.services.demo_studio.designs import DESIGNS
from app.services.demo_studio.generator import Snapshot, generate_spec, new_section, restyle
from app.services.demo_studio.recipes import TEMPLATES
from app.services.demo_studio.renderer import AssetRef, render_site
from app.services.demo_studio.spec import BusinessInfo, load_spec, spec_json

GOLDEN = Path(__file__).resolve().parent / "golden" / "demo_v1"
SITE_DIR = renderer.SITE_DIR
NOW = datetime(2026, 1, 15, 9, 30, tzinfo=timezone.utc)      # generated_at and footer year
ORIGIN = "http://testserver"
MODES = ("preview", "editable", "public", "export")
FULL_HTML_MODES = ("editable", "public")                      # stored in full for rich cases


def sha(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# ---------- business data (test data, never a real business) ----------

def snapshot(kind: str) -> Snapshot:
    if kind == "bare":
        info = {"id": 1, "name": "Тестовий заклад"}
        return Snapshot(info=BusinessInfo.model_validate(info).model_dump(mode="json"))
    info = {
        "id": 1, "name": "Кав'ярня «Ранок» & Co", "category": "Кав'ярня", "city": "Львів",
        "region": "Львівська область", "address": "вул. Тестова, 1",
        "phones": ["+380671234567", "+380501112233"], "emails": ["hello@example.com"],
        "socials": [{"platform": "instagram", "url": "https://instagram.com/ranok_test", "label": "@ranok_test"},
                    {"platform": "telegram", "url": "https://t.me/ranok_test", "label": "@ranok_test"},
                    {"platform": "viber", "url": "viber://chat?number=%2B380671234567", "label": "Viber"}],
        "website": "https://example.com",
        "hours": [{"days": "Пн–Пт", "time": "08:00–20:00"}, {"days": "Сб–Нд", "time": "09:00–18:00"}],
        "hours_source": "OpenStreetMap",
        "facts": [{"key": "cuisine", "label": "Кухня: кава, десерти", "source": "OpenStreetMap"},
                  {"key": "outdoor_seating", "label": "Літня тераса", "source": "OpenStreetMap"},
                  {"key": "wifi", "label": "Wi-Fi", "source": "OpenStreetMap"}],
        "lat": 49.8397, "lon": 24.0297,
    }
    return Snapshot(info=BusinessInfo.model_validate(info).model_dump(mode="json"),
                    description="Тестовий опис закладу: кава, сніданки й тиша.")


# ---------- hand-filled "rich" demos ----------

ASSET_IDS = tuple(range(1, 9))


def assets(mode: str) -> dict:
    if mode == "export":
        return {i: AssetRef(url=f"assets/images/img-{i}.jpg", width=1200, height=800) for i in ASSET_IDS}
    return {i: AssetRef(url=f"{ORIGIN}/api/demo-studio/demos/1/assets/{i}/file", width=1200, height=800)
            for i in ASSET_IDS}


ACTIONS = [
    {"kind": "call", "label": "Зателефонувати"}, {"kind": "email", "label": "Написати"},
    {"kind": "messenger", "label": ""}, {"kind": "section", "label": "До меню", "target": "s-menu-0"},
    {"kind": "link", "label": "Сайт", "target": "https://example.com/a?b=1&c=2"}, {"kind": "none"},
]


def _content(kind: str, n: int) -> dict:
    act = lambda i: dict(ACTIONS[(n + i) % len(ACTIONS)])  # noqa: E731
    head = {"heading": f"Заголовок «{kind}» №{n}", "lede": "Вступ <b>не HTML</b> & «лапки»\nдругий рядок"}
    img = lambda i: ASSET_IDS[(n + i) % len(ASSET_IDS)]  # noqa: E731
    if kind == "hero":
        return {"eyebrow": "Тест · Львів", "title": "Ранок <script>alert(1)</script>",
                "subtitle": "Абзац один.\n\nАбзац два з переносом\nрядка.", "image": img(0),
                "primary": act(0), "secondary": act(1), "show_facts": n % 2 == 0}
    if kind == "about":
        return {**head, "body": "Текст про заклад.\n\nЩе абзац.", "image": img(0), "image_2": img(1),
                "facts": [{"label": "Відкрито", "value": "2015"}, {"label": "Місць", "value": "40"}]}
    if kind == "services":
        return {**head, "items": [{"title": f"Послуга {i}", "text": "Опис", "price": f"{100 * i} грн",
                                   "duration": "30 хв", "icon": sec.ICONS[i], "image": img(i)} for i in range(1, 5)]}
    if kind == "menu":
        return {**head, "note": "Ціни тестові", "items": [
            {"group": ("Кава" if i < 3 else "Десерти"), "name": f"Позиція {i}", "description": "Опис позиції",
             "price": f"{50 + i} грн", "tag": ("Хіт" if i == 1 else ""), "image": img(i)} for i in range(1, 6)]}
    if kind == "pricing":
        return {**head, "note": "Примітка", "items": [
            {"group": ("Стрижки" if i < 3 else "Догляд"), "name": f"Послуга {i}", "price": f"{200 + i} грн",
             "duration": "45 хв", "note": ("Знижка" if i == 2 else "")} for i in range(1, 5)]}
    if kind == "gallery":
        return {**head, "images": [{"image": img(i), "caption": f"Фото {i}", "alt": f"Опис фото {i}"} for i in range(5)]}
    if kind == "team":
        return {**head, "members": [{"name": f"Людина {i}", "role": "Бариста", "bio": "Коротко", "photo": img(i)}
                                    for i in range(3)]}
    if kind == "advantages":
        return {**head, "items": [{"title": f"Перевага {i}", "text": "Пояснення", "icon": sec.ICONS[-i]} for i in range(1, 5)]}
    if kind == "testimonials":
        return {**head, "items": [{"quote": f"Тестовий відгук {i}", "author": f"Автор {i}", "source": "Google"}
                                  for i in range(3)]}
    if kind == "faq":
        return {**head, "items": [{"question": f"Питання {i}?", "answer": "Відповідь.\nДругий рядок."} for i in range(4)]}
    if kind == "cta":
        return {"heading": "Чекаємо на вас", "text": "Текст заклику", "primary": act(0), "secondary": act(2)}
    if kind == "contact":
        return {**head, "show_hours": n % 2 == 0, "show_map": True, "show_socials": n % 3 != 0, "note": "Примітка"}
    if kind == "location":
        return {**head, "directions": "Від центру — 5 хвилин пішки.", "image": img(0), "show_map": n % 2 == 1}
    if kind == "booking":
        return {**head, "primary": act(0), "secondary": act(3), "note": "Умови запису"}
    raise KeyError(kind)


PRESETS = {"about": "atmosphere", "menu": "signature", "team": "barbers", "advantages": "amenities",
           "gallery": "works", "services": "directions"}
COMPONENT_SETS = [
    None,   # the design's own components
    {"components": {"button": "square", "card": "raised", "header": "static", "footer": "simple"},
     "animation": {"enabled": False, "intensity": "subtle", "smooth_scroll": True, "hover": True},
     "responsive": {"mobile_menu": "inline", "call_bar": False, "mobile_columns": 2, "reduce_decor": False}},
    {"components": {"button": "rounded", "card": "glass", "header": "sticky", "footer": "detailed"},
     "animation": {"enabled": True, "intensity": "expressive", "smooth_scroll": False, "hover": False},
     "responsive": {"mobile_menu": "drawer", "call_bar": True, "mobile_columns": 1, "reduce_decor": True}},
]


def rich_spec(design: str, k: int) -> dict:
    """All section types whose k-th layout variant exists, filled with test content."""
    base = spec_json(generate_spec(snapshot("full"), "cafe", design, now=NOW))
    out, n = [], 0
    for kind in sec.SECTION_KEYS:
        variants = sec.SECTION_TYPES[kind].variant_keys
        if k >= len(variants):
            continue
        st = {"background": [b for b, _ in sec.BACKGROUNDS][n % 4], "align": [a for a, _ in sec.ALIGNS][n % 2],
              "width": [w for w, _ in sec.WIDTHS][n % 3], "spacing": [s for s, _ in sec.SPACINGS][(n + k) % 3],
              "columns": (2, 3, 4)[n % 3], "show_heading": n != 3}
        an = {"effect": [e for e, _ in sec.EFFECTS][(n + k) % len(sec.EFFECTS)], "stagger": n % 2 == 0,
              "duration": [d for d, _ in sec.DURATIONS][n % 3], "delay": (0, 120, 400)[n % 3],
              "hover": [h for h, _ in sec.HOVERS][(n + k) % len(sec.HOVERS)]}
        out.append({"id": f"s-{kind}-{k}", "type": kind, "title": f"{sec.SECTION_TYPES[kind].label[:40]} {k}",
                    "visible": True, "in_nav": n != 5, "order": n + 1, "variant": variants[k],
                    "preset": PRESETS.get(kind) if k == 1 else None, "settings": st, "animation": an,
                    "content": _content(kind, n)})
        n += 1
    # a hidden section must never be rendered
    out.append({"id": "s-hidden", "type": "faq", "title": "Прихована", "visible": False, "order": n + 1,
                "content": {"heading": "Не показувати", "items": [{"question": "?", "answer": "!"}]}})
    for s in out:   # "go to section" buttons point at this spec's menu section
        for key in ("primary", "secondary"):
            action = s["content"].get(key)
            if isinstance(action, dict) and action.get("kind") == "section":
                action["target"] = f"s-menu-{k}"
    base["sections"] = out
    base["meta"] = {**base["meta"], "show_demo_note": k != 2, "description": "Тестове демо"}
    if COMPONENT_SETS[k]:
        base.update(COMPONENT_SETS[k])
    return spec_json(load_spec(base))


# ---------- the case list ----------

def cases() -> dict:
    """case id -> spec dict (validated, canonical JSON form)."""
    out = {}
    for snap in ("full", "bare"):
        for d in DESIGNS:
            for t in TEMPLATES:
                out[f"gen:{snap}:{d}:{t}"] = spec_json(generate_spec(snapshot(snap), t, d, now=NOW))
    for d, design in DESIGNS.items():
        for p in design.palettes:
            if p != design.default_palette:
                out[f"pal:{d}:{p}"] = spec_json(generate_spec(snapshot("full"), "cafe", d, p, now=NOW))
    for d in DESIGNS:
        for k in range(3):
            out[f"rich:{d}:{k}"] = rich_spec(d, k)
    return out


def build_case(case_id: str) -> dict:
    """One case, built now (not cached): a changed generator shows up immediately."""
    kind, *rest = case_id.split(":")
    if kind == "gen":
        snap, design, template = rest
        return spec_json(generate_spec(snapshot(snap), template, design, now=NOW))
    if kind == "pal":
        design, palette = rest
        return spec_json(generate_spec(snapshot("full"), "cafe", design, palette, now=NOW))
    design, k = rest
    return rich_spec(design, int(k))


def render(spec: dict, mode: str):
    real_mode = "preview" if mode == "editable" else mode
    return render_site(load_spec(spec), mode=real_mode, assets=assets(real_mode), img_src=ORIGIN,
                       now=NOW, editable=mode == "editable")


SECTION_TAG = re.compile(r'<section id="([^"]+)" class="([^"]+)" data-ps-section')
INLINE = re.compile(r"<(script|style)(?: [^>]*)?>(.*?)</\1>", re.S)


def summary(result) -> dict:
    html = result.html
    return {
        "html": sha(html), "bytes": len(html.encode("utf-8")),
        "css": sha(result.css), "js": sha(result.js), "csp": sha(result.csp),
        "sections": [f"{i} | {c}" for i, c in SECTION_TAG.findall(html)],
        "skipped": list(result.skipped),
        "inline": [f"{tag}:{sha(body)[:16]}" for tag, body in INLINE.findall(html)],
        "external": sorted(set(re.findall(r'(?:src|href)="(assets/[^"]+|https?://[^"]+)"', html))),
    }


def case_mode_pairs(all_cases: dict):
    for case_id, spec in all_cases.items():
        modes = MODES if case_id.startswith("rich:") or case_id.startswith("gen:full:") else ("preview", "public", "export")
        for mode in modes:
            yield case_id, spec, mode


def html_file(case_id: str, mode: str) -> Path:
    return GOLDEN / "html" / f"{case_id.replace(':', '__')}.{mode}.html"


def spec_file(case_id: str) -> Path:
    return GOLDEN / "specs" / f"{case_id.replace(':', '__')}.json"


# ---------- resources, API surface, editor data, transformations ----------

def resources() -> dict:
    """sha256 of every file the v1 renderer reads (site/templates, site/assets)."""
    return {p.relative_to(SITE_DIR).as_posix(): sha(p.read_bytes())
            for p in sorted(SITE_DIR.rglob("*")) if p.is_file()}


def surface() -> dict:
    """What other code and stored demos rely on: keys, variants, fields, options."""
    return {
        "schema_version": spec_mod.SCHEMA_VERSION, "design_keys": list(spec_mod.DESIGN_KEYS),
        "template_keys": list(spec_mod.TEMPLATE_KEYS), "fonts": {k: v[1] for k, v in spec_mod.FONTS.items()},
        "sections": {k: {"variants": list(t.variant_keys), "fields": [f.describe() for f in t.fields],
                         "placeholders": t.placeholders, "nav": t.nav} for k, t in sec.SECTION_TYPES.items()},
        "options": {name: [k for k, _ in getattr(sec, name)] for name in
                    ("ACTION_KINDS", "EFFECTS", "DURATIONS", "HOVERS", "BACKGROUNDS", "ALIGNS", "WIDTHS", "SPACINGS")},
        "icons": list(sec.ICONS), "limits": sec.LIMITS,
        "designs": {k: d.describe() | {"scripts": list(d.scripts), "effects": d.effects, "variants": d.variants}
                    for k, d in DESIGNS.items()},
        "templates": {k: t.describe() for k, t in TEMPLATES.items()},
        "renderer": {"modes": list(renderer.MODES), "spacing": renderer.SPACING, "radius": renderer.RADIUS,
                     "container": renderer.CONTAINER, "editor_assets": list(renderer.EDITOR_ASSETS)},
        "generator": {"default_titles": generator.DEFAULT_TITLES, "fallback": generator.FALLBACK_TEMPLATE},
    }


def catalog() -> dict:
    from app.services.demo_studio.service import catalog as build
    return build(5)


def transforms() -> dict:
    """Editor operations done by the server: adding each section type, switching designs."""
    out = {}
    for d in DESIGNS:
        base = generate_spec(snapshot("full"), "restaurant", d, now=NOW)
        for kind in sec.SECTION_KEYS:
            if kind == "hero":
                continue
            spec, sid = new_section(base, kind, after="about" if kind == "faq" else None)
            out[f"add:{d}:{kind}"] = f"{sid}:{sha(canonical(spec_json(spec)))}"
        for target, design in DESIGNS.items():
            palette = list(design.palettes)[-1]
            out[f"restyle:{d}>{target}:{palette}"] = sha(canonical(spec_json(restyle(base, target, palette))))
    return out


README_DEMO = {"id": 7, "revision": 3}     # fixed demo number / revision for the README golden


def readme_text(spec: dict) -> str:
    """README.md of the ZIP for a spec, with fixed demo id, revision, stem and time."""
    from types import SimpleNamespace
    from app.services.demo_studio.export import readme
    return readme(load_spec(spec), SimpleNamespace(**README_DEMO), "7-test-website", 8, NOW)


def normalize_readme(text: str, stem: str, demo_id: int, revision: int) -> str:
    """A README written by the app -> the form of readme_text() (time, id, revision, stem)."""
    text = re.sub(r"PROSPECT STUDIO \d\d\.\d\d\.\d{4} \d\d:\d\d UTC",
                  f"PROSPECT STUDIO {NOW:%d.%m.%Y %H:%M} UTC", text)
    text = text.replace(f"Демо №{demo_id}, ревізія {revision}.",
                        f"Демо №{README_DEMO['id']}, ревізія {README_DEMO['revision']}.")
    text = text.replace(f"`{stem}/index.html`", "`7-test-website/index.html`")
    return re.sub(r"фото сайту \(\d+ шт\.\)", "фото сайту (8 шт.)", text)


def build_manifest(all_cases: dict) -> dict:
    from app.services.demo_studio.export import site_images
    renders = {}
    for case_id, spec, mode in case_mode_pairs(all_cases):
        renders[f"{case_id}#{mode}"] = summary(render(spec, mode))
    return {
        "about": "Golden reference of the v1 Demo Studio (stage 1). Regenerate only on purpose: "
                 "python -m tests.demo_v1_cases --write",
        "now": NOW.isoformat(), "origin": ORIGIN,
        "specs": {cid: sha(canonical(s)) for cid, s in all_cases.items()},
        "renders": renders, "resources": resources(), "surface": sha(canonical(surface())),
        "catalog": sha(canonical(catalog())), "transforms": transforms(),
        "export_images": {cid: [f"{i}={name}" for i, name in site_images(load_spec(s))]
                          for cid, s in all_cases.items() if cid.startswith("rich:")},
        "readme": {cid: sha(readme_text(s)) for cid, s in all_cases.items() if cid.startswith("rich:")},
    }


def write_golden() -> None:
    all_cases = cases()
    manifest = build_manifest(all_cases)
    for sub in ("html", "specs"):
        (GOLDEN / sub).mkdir(parents=True, exist_ok=True)
        for old in (GOLDEN / sub).iterdir():
            old.unlink()
    for case_id, spec in all_cases.items():
        if case_id.startswith("rich:") or case_id in ("gen:full:apple_glass:cafe", "gen:bare:premium_dark:restaurant"):
            spec_file(case_id).write_bytes((json.dumps(spec, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        if case_id.startswith("rich:"):
            for mode in FULL_HTML_MODES:
                html_file(case_id, mode).write_bytes(render(spec, mode).html.encode("utf-8"))
            if case_id.endswith(":0"):
                html_file(case_id, "readme").with_suffix(".md").write_bytes(readme_text(spec).encode("utf-8"))
    (GOLDEN / "surface.json").write_bytes(json.dumps(surface(), ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"))
    (GOLDEN / "catalog.json").write_bytes(json.dumps(catalog(), ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"))
    (GOLDEN / "manifest.json").write_bytes(json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8"))
    print(f"cases={len(all_cases)} renders={len(manifest['renders'])} resources={len(manifest['resources'])} "
          f"transforms={len(manifest['transforms'])} -> {GOLDEN}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--write", action="store_true", help="regenerate the golden files (deliberate act)")
    if not parser.parse_args().write:
        sys.exit("Nothing done. Use --write to regenerate the golden files on purpose.")
    write_golden()
