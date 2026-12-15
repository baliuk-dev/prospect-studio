"""The renderer of format-2 demos (template library). The old renderer is not changed.

Same modes and guarantees as the old renderer:
  preview   editor iframe (srcdoc, sandbox): placeholders, editor messages
  editable  preview + the visual-editing layer (data-ps-* attributes, editor.js / editor.css)
  public    client page /p/{token}, "Відкрити окремо": no placeholders, empty sections skipped
  export    static site (ZIP, publication): relative assets/..., no CSP meta

Templates of a package run in a SandboxedEnvironment with autoescape and StrictUndefined and
see only the files of their own package (no filesystem access): every value of the spec is
escaped plain text. Inline CSS/JS are allowed by CSP hashes; library files (engine, vendor,
fonts, template CSS/JS/images) are loaded from the app's library route under CSP path
sources; without a trusted origin they are left out (system fonts, poster, no 3D) and the
page still works. Reused read-only from the old renderer: the visual-editing layer, button
resolution, the content check of sections and runtime.js (the editor's message protocol).
"""
import json
from datetime import datetime, timezone
from typing import Callable, Optional

from jinja2 import ChoiceLoader, DictLoader, StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from markupsafe import Markup, escape

from app.services.demo_studio import renderer as v1
from app.services.demo_studio.icons import icon
from app.services.demo_studio.sections import SECTION_TYPES
from app.services.demo_studio2.spec2 import LibrarySpec
from app.services.template_library.integration import ROUTE, export_files, export_name, plan_resources, url_path
from app.services.template_library.snapshot import Snapshot

MODES = ("preview", "editable", "public", "export")
# Base of the page shell only (every template brings its own design): the skip link, the demo
# note, editor placeholders and the theme colours / fonts on the body.
BASE_CSS = ("body{margin:0;background:var(--bg);color:var(--text);font-family:var(--font-b)}"
            ".skip{position:absolute;left:-9999px;top:8px}.skip:focus{left:8px;z-index:100;background:var(--surface);"
            "color:var(--text);padding:8px 12px}"
            ".demo-note{font:12px/1.4 system-ui,sans-serif;text-align:center;padding:6px 12px;background:var(--surface);"
            "color:var(--muted)}"
            ".ps-ph{border:1px dashed var(--line);border-radius:6px;padding:8px 12px;color:var(--muted);"
            "font:13px/1.4 system-ui,sans-serif}"
            "@media (prefers-reduced-motion: reduce){*{animation:none!important;transition:none!important}}"
            # default call bar (mobile, with a phone): zero specificity, so any template rule wins
            ":where(.tpl-callbar){display:none}"
            "@media (max-width:760px){:where(.has-callbar .tpl-callbar){display:flex;position:fixed;left:12px;right:12px;"
            "bottom:12px;z-index:90;align-items:center;justify-content:center;gap:8px;min-height:48px;border-radius:999px;"
            "background:var(--accent);color:var(--on-accent);text-decoration:none;font-weight:600}}")
FALLBACK_FONTS = {"heading": 'Georgia, "Times New Roman", serif', "body": 'system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif'}

PAGE = """<!doctype html>
<html lang="uk" class="{{ html_classes }}" data-mode="{{ page_mode }}" data-design="{{ template_id }}" data-template="{{ template_id }}@{{ template_version }}" data-intensity="{{ site.motion.intensity }}"{% if settle %} data-settle="1"{% endif %}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
{% if inline %}<meta http-equiv="Content-Security-Policy" content="{{ csp_meta }}">
<meta name="robots" content="noindex, nofollow">
{% endif %}<meta name="referrer" content="no-referrer">
<title>{{ meta.title or biz.name }}</title>
{% if meta.description %}<meta name="description" content="{{ meta.description }}">
{% endif %}<meta name="theme-color" content="{{ site.theme.colors.background }}">
<meta name="generator" content="Prospect Studio · {{ template_id }} {{ template_version }}">
{% for href in lib_styles %}<link rel="stylesheet" href="{{ href }}">
{% endfor %}{% if inline %}<style>{{ css }}</style>
{% else %}<link rel="stylesheet" href="assets/css/style.css">
{% endif %}<script type="application/ld+json">{{ jsonld }}</script>
</head>
<body id="top" class="tpl tpl-{{ template_id }}">
<a class="skip" href="#main">Перейти до змісту</a>
{% if meta.show_demo_note %}<div class="demo-note" role="note">Демонстраційна версія сайту «{{ biz.name }}»</div>
{% endif %}{% if has_part("header") %}{% include "components/header.html" %}{% else %}<header class="tpl-header" data-header><a class="tpl-brand" href="#top">{{ biz.name }}</a>
<nav class="tpl-nav" aria-label="Меню сайту">{% for s in nav %}<a href="#{{ s.id }}">{{ s.title }}</a>{% endfor %}</nav></header>
{% endif %}<main id="main">
{% for s in sections %}{% set c = s.content %}<section id="{{ s.id }}" class="{{ section_class(s) }}" data-ps-section="{{ s.id }}" data-slot="{{ s.slot }}" {{ anim(s) }} aria-label="{{ s.title }}"{% if editable %} data-ps-type="{{ s.type }}" data-ps-label="{{ section_label(s) }}: {{ s.title }}"{% endif %}{{ scene_attrs(s) }}>
{% include slot_template(s) %}
</section>
{% endfor %}</main>
{% if has_part("footer") %}{% include "components/footer.html" %}{% else %}<footer class="tpl-footer"><p>© {{ year }} {{ biz.name }}</p></footer>
{% endif %}{% if site.responsive.call_bar and biz.phones %}{% if has_part("callbar") %}{% include "components/callbar.html" %}{% else %}<a class="tpl-callbar" href="tel:{{ biz.phones[0] }}">{{ icon('phone') }}<span>Зателефонувати</span></a>{% endif %}
{% endif %}{% if inline %}{% for script in scripts %}<script>{{ script }}</script>
{% endfor %}{% else %}<script src="assets/js/main.js"></script>
{% endif %}{% for src in lib_scripts %}<script src="{{ src }}"></script>
{% endfor %}</body>
</html>
"""


def _theme_css(spec: LibrarySpec, fonts: dict, scale: dict) -> str:
    c, extra = spec.theme.colors, spec.theme.extra
    on_accent = "#0b0b0b" if v1._contrast(c.accent, "#0b0b0b") >= v1._contrast(c.accent, "#ffffff") else "#ffffff"
    accent_ink = c.accent if v1._contrast(c.accent, c.background) >= 3 else c.text
    rules = [f"--bg:{c.background}", f"--surface:{c.surface}", f"--text:{c.text}", f"--muted:{c.muted}",
             f"--accent:{c.accent}", f"--accent-2:{c.accent_2}", f"--line:{c.line}", f"--on-accent:{on_accent}",
             f"--accent-ink:{accent_ink}", f"--font-h:{fonts['heading']}", f"--font-b:{fonts['body']}"]
    rules += [f"--x-{k.replace('_', '-')}:{v}" for k, v in sorted(extra.items())]
    rules += [f"--fs-{k.replace('_', '-')}:{v}" for k, v in sorted(scale.items())]   # values checked by the manifest
    return ":root{" + ";".join(rules) + "}"


def _font_faces(snapshot: Snapshot, url_for: Optional[Callable[[str], str]]) -> tuple[str, dict]:
    """@font-face rules of the font packages and the CSS stacks of the heading / body roles."""
    manifest = snapshot.manifest()
    families, faces = {}, []
    for label, _ in snapshot.packages[1:]:
        raw = snapshot.manifests[label]
        if raw["kind"] != "font":
            continue
        family = raw["font"]["family"]
        families[raw["id"]] = family
        if url_for is None:
            continue
        declared = {f.get("file"): f for f in raw["font"].get("faces", []) if isinstance(f, dict)}
        for rel in sorted(raw["files"]):
            if not rel.endswith(".woff2"):
                continue
            face = declared.get(rel, {})
            parts = [f"font-family:{json.dumps(family)}", "font-display:swap",
                     f"font-weight:{face.get('weight', '100 900')}", f"font-style:{face.get('style', 'normal')}",
                     f"src:url({json.dumps(url_for(f'font/{raw['id']}/{raw['version']}/{rel}'))}) format(\"woff2\")"]
            if face.get("unicode_range"):
                parts.append(f"unicode-range:{face['unicode_range']}")
            faces.append("@font-face{" + ";".join(parts) + "}")
    typography = manifest["typography"]
    stacks = {}
    for role in ("heading", "body"):
        family = families.get(typography[role]["font"])
        stacks[role] = (json.dumps(family) + "," if family and url_for else "") + FALLBACK_FONTS[role]
    return "\n".join(faces), stacks


def _json_ld(spec: LibrarySpec) -> str:
    biz = spec.business
    data = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": biz.name}
    if spec.meta.description:
        data["description"] = spec.meta.description
    if biz.address or biz.city:
        data["address"] = {k: v for k, v in {"@type": "PostalAddress", "streetAddress": biz.address,
                                              "addressLocality": biz.city, "addressCountry": "UA"}.items() if v}
    if biz.phones:
        data["telephone"] = biz.phones[0]
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render(snapshot: Snapshot, spec: LibrarySpec, *, mode: str = "preview", assets: Optional[dict] = None,
           img_src: str = "'self'", origin: Optional[str] = None, settle: bool = False,
           now: Optional[datetime] = None) -> v1.RenderResult:
    if mode not in MODES:
        raise ValueError("unknown render mode")
    editable = mode == "editable"
    page_mode = "preview" if editable else mode
    preview = page_mode == "preview"
    inline = mode != "export"
    assets = dict(assets or {})
    manifest = snapshot.manifest()
    template_id, version = snapshot.ref.id, snapshot.ref.version
    plan = plan_resources(snapshot, mode if mode != "editable" else "preview", origin=origin)
    degraded = plan.degraded

    def lib_url(logical: str) -> Optional[str]:
        if mode == "export":
            return export_name(logical)
        return None if degraded else origin + url_path(snapshot, logical)

    def css_url(logical: str) -> str:      # from assets/css/style.css in a static site
        return "../" + export_name(logical)[len("assets/"):] if mode == "export" else lib_url(logical)

    faces, stacks = _font_faces(snapshot, None if degraded and mode != "export" else css_url)

    sections_all = spec.visible_sections()
    rendered, skipped = [], []
    for section in sections_all:
        if preview or v1.has_content(spec, section, assets):
            rendered.append(section)
        else:
            skipped.append(section.id)
    rendered_ids = {s.id for s in rendered}
    slots = {s["slot"]: s for s in manifest["sections"] + manifest.get("optional_sections", [])}
    nav = [s for s in rendered if s.in_nav and SECTION_TYPES[s.type].nav]
    edits = v1.EditMap(rendered, editable)

    def action(a):
        if a is None or a.kind == "none":
            return None
        resolved = v1._resolve(spec, a, rendered_ids)
        if resolved:
            return resolved
        if preview and a.kind in v1.MISSING:
            return {"href": "", "missing": v1.MISSING[a.kind].format(label=a.label or "Кнопка")}
        return None

    def image(asset_id):
        return assets.get(asset_id) if asset_id is not None else None

    def placeholder(section, key: str) -> str:
        return SECTION_TYPES[section.type].placeholders.get(key, "") if preview else ""

    def anim(section) -> Markup:
        # The template and the engine own the motion (data-reveal / data-parallax, intensity);
        # the old per-section reveal of runtime.js stays off for library pages.
        return Markup('data-anim="none"')

    def scene_attrs(section) -> Markup:
        scene = manifest.get("scene")
        if not scene or scene["slot"] != section.slot or not spec.scene.enabled or not plan.lazy:
            return Markup("")
        params = {k: p["default"] for k, p in scene["params"].items()}
        params.update(spec.scene.params)
        params["quality"] = spec.scene.quality
        c = spec.theme.colors
        params["colors"] = [c.accent, c.accent_2, c.text]          # the scene is lit by the palette
        poster = lib_url(f"template/{scene['poster']}")
        out = f' data-scene="{escape(scene["preset"])}" data-scene-src="{escape(plan.lazy[0])}" ' \
              f"data-scene-params='{escape(json.dumps(params, sort_keys=True))}'"
        if poster:
            out += f' data-scene-poster="{escape(poster)}"'
        return Markup(out)

    def section_class(section) -> str:
        st = section.settings
        return (f"sec sec--{section.type} slot-{section.slot} v-{section.variant} bg-{st.background} "
                f"al-{st.align}" + ("" if st.show_heading else " no-head"))

    files = {rel: snapshot.files[f"template/{rel}"].decode("utf-8") for rel in manifest["files"]
             if rel.endswith(".html") and f"template/{rel}" in snapshot.files}
    env = SandboxedEnvironment(loader=ChoiceLoader([DictLoader({"__page__.html": PAGE}), DictLoader(files)]),
                               autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    # `first` of an empty sequence is None (Jinja's own gives an Undefined that StrictUndefined turns
    # into an error): "the booking section, if the page has one" must not fail when it was skipped.
    env.filters.update(phone=v1.phone_display, paras=v1.paragraphs, initials=v1.initials,
                       first=lambda seq: next(iter(seq), None))
    env.globals.update(icon=icon, groups=v1.groups, place_text=v1.place_text, platform_labels=v1.PLATFORM_LABELS,
                       platform_icons=v1.PLATFORM_ICONS)

    css_parts = [_theme_css(spec, stacks, manifest["typography"].get("scale", {})), BASE_CSS] + ([faces] if faces else [])
    scripts = [v1.asset_text("runtime.js")]
    if editable:
        css_parts.append(v1.asset_text("editor.css"))
        scripts.append(v1.asset_text("editor.js"))
    css = v1._normalize("\n".join(css_parts))
    ld = _json_ld(spec)
    lib = f"{origin}{ROUTE}/" if origin and not degraded else ""
    policy = (f"default-src 'none'; style-src {v1.csp_hash(css)}{' ' + lib if lib else ''}; "
              f"script-src {' '.join(v1.csp_hash(s) for s in scripts + [ld])}{' ' + lib if lib else ''}; "
              f"img-src {img_src}{' ' + lib if lib else ''} data:; "
              + (f"font-src {lib}; " if lib else "") + "base-uri 'none'; form-action 'none'")
    html_classes = " ".join(filter(None, [
        "theme-dark" if v1._luminance(spec.theme.colors.background) < 0.2 else "theme-light",
        "smooth", "" if spec.motion.enabled else "anim-off", "ps-visual" if editable else "",
        "lib-degraded" if degraded else "", "has-callbar" if spec.responsive.call_bar and spec.business.phones else ""]))
    context = {
        "site": spec, "biz": spec.business, "meta": spec.meta, "mode": page_mode, "page_mode": page_mode,
        "preview": preview, "editable": editable, "inline": inline, "settle": settle,
        "template_id": template_id, "template_version": version, "sections": rendered, "nav": nav,
        "css": Markup(css), "scripts": [Markup(s) for s in scripts], "jsonld": Markup(ld), "csp_meta": policy,
        "html_classes": html_classes, "year": (now or datetime.now(timezone.utc)).year,
        "map_url": v1.map_url(spec.business), "lib_styles": plan.styles, "lib_scripts": plan.scripts,
        "action": action, "image": image, "placeholder": placeholder, "anim": anim, "scene_attrs": scene_attrs,
        "section_class": section_class, "section_label": lambda s: SECTION_TYPES[s.type].label,
        "slot_template": lambda s: slots[s.slot]["template"], "has_part": lambda name: f"components/{name}.html" in files,
        "lib_image": lambda rel: lib_url(f"template/{rel}"),
        "ed": edits.text, "edt": edits.wrapped, "ea": edits.action, "ei": edits.image, "ep": edits.placeholder,
    }
    html = env.get_template("__page__.html").render(**context)
    result = v1.RenderResult(html=html, csp=policy + "; frame-ancestors 'self'",
                             sections=[s.id for s in rendered], skipped=skipped, css=css,
                             js="\n;\n".join(scripts))
    result.files = export_files(snapshot) if mode == "export" else []
    return result
