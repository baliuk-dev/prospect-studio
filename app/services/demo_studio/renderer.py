"""Rendering a validated site_spec to one self-contained HTML document.

Jinja2 with autoescape: every value of the spec is plain text and is escaped; the only
markup is the template's own. A section is rendered by the design's template
(site/templates/designs/<design>/sections/<type>.html) when the design has one, else by
the shared one (site/templates/common/sections/<type>.html).

The document carries its CSS and JS inline (core + design + theme), so it works as an
iframe srcdoc and offline, under a strict Content-Security-Policy: no inline handlers,
no style attributes, scripts and styles allowed only by their sha256 hashes, no
network access except images of the demo itself.

Modes:
- "preview" (editor): empty fields show placeholders ("Додайте ..."), empty sections
  are shown with their placeholders, the page talks to the editor via postMessage;
  editable=True adds the visual editing layer (stage 10): data-ps-* attributes on
  editable texts, buttons and images, plus editor.css / editor.js;
- "public": no placeholders, sections without content are skipped: the client mode,
  the client link /p/{token} and "Відкрити окремо";
- "export": the public page for a static site (ZIP export): CSS and JS are separate
  files (assets/css/style.css, assets/js/main.js), image URLs are relative, no CSP meta
  and no noindex (the files are meant to be hosted as a normal site).
The editing attributes and editor files never appear outside the editable preview.
"""
import base64
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup, escape

from app.services.demo_studio.designs import get_design
from app.services.demo_studio.icons import icon
from app.services.demo_studio.recipes import get_template, preset_placeholders
from app.services.demo_studio.sections import SECTION_TYPES, field_map
from app.services.demo_studio.spec import FONTS, SiteSpec

SITE_DIR = Path(__file__).resolve().parent / "site"
TEMPLATES_DIR = SITE_DIR / "templates"
ASSETS_DIR = SITE_DIR / "assets"
MODES = ("preview", "public", "export")
EDITOR_ASSETS = ("editor.css", "editor.js")
PLATFORM_ICONS = {"instagram", "facebook", "telegram", "tiktok", "viber", "whatsapp",
                  "youtube", "linkedin", "x", "threads"}
PLATFORM_LABELS = {
    "instagram": "Instagram", "facebook": "Facebook", "telegram": "Telegram",
    "tiktok": "TikTok", "viber": "Viber", "whatsapp": "WhatsApp", "youtube": "YouTube",
    "linkedin": "LinkedIn", "x": "X", "threads": "Threads", "other": "Посилання",
}
SPACING = {"compact": "0.78", "regular": "1", "airy": "1.3"}
RADIUS = {"sharp": ("2px", "3px"), "soft": ("10px", "18px"), "round": ("16px", "30px")}
CONTAINER = {"narrow": "1000px", "regular": "1180px", "wide": "1340px"}


@dataclass(frozen=True)
class AssetRef:
    url: str
    width: Optional[int] = None
    height: Optional[int] = None


@dataclass
class RenderResult:
    html: str
    csp: str                                 # for a Content-Security-Policy header
    sections: list = field(default_factory=list)   # ids of rendered sections, in order
    skipped: list = field(default_factory=list)    # visible sections skipped as empty
    css: str = ""                            # the page's stylesheet (separate file in export)
    js: str = ""                             # the page's scripts (separate file in export)


# ---------- helpers available in templates ----------

def phone_display(value: str) -> str:
    """+380671234567 -> +380 67 123 45 67 (other numbers stay as stored)."""
    if value and value.startswith("+380") and len(value) == 13 and value[1:].isdigit():
        d = value[4:]
        return f"+380 {d[:2]} {d[2:5]} {d[5:7]} {d[7:]}"
    return value or ""


def paragraphs(value: str) -> Markup:
    """Plain text -> escaped <p> paragraphs (blank line) with <br> (single line break)."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", value or "") if b.strip()]
    return Markup("".join(
        "<p>" + "<br>".join(str(escape(line)) for line in block.split("\n")) + "</p>"
        for block in blocks))


def initials(value: str) -> str:
    words = [w for w in re.split(r"[\s\-]+", value or "") if w]
    return "".join(w[0] for w in words[:2]).upper() or "•"


def groups(items, key: str = "group") -> list:
    """Items grouped by a field, in the order the groups first appear."""
    out: dict = {}
    for item in items:
        out.setdefault((getattr(item, key, "") or "").strip(), []).append(item)
    return [{"name": name, "items": rows, "key": f"g{index}"}
            for index, (name, rows) in enumerate(out.items(), start=1)]


def place_text(biz) -> str:
    """Address with the city, unless the address already names it."""
    address, city = (biz.address or "").strip(), (biz.city or "").strip()
    if address and city and city.lower() not in address.lower():
        return f"{address}, {city}"
    return address or city


def map_url(biz) -> str:
    if biz.lat is not None and biz.lon is not None:
        return f"https://www.google.com/maps/search/?api=1&query={biz.lat:.6f},{biz.lon:.6f}"
    place = ", ".join(filter(None, [biz.address, biz.city]))
    return ("https://www.google.com/maps/search/?api=1&query=" + quote(place)) if place else ""


def _luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def theme_css(spec: SiteSpec) -> str:
    colors, theme = spec.theme.colors, spec.theme
    on_accent = "#0b0b0b" if _contrast(colors.accent, "#0b0b0b") >= _contrast(
        colors.accent, "#ffffff") else "#ffffff"
    # Accent as text on the page background: fall back to the text colour if too pale.
    accent_ink = colors.accent if _contrast(colors.accent, colors.background) >= 3 else colors.text
    r_sm, r_lg = RADIUS[theme.radius]
    return (
        ":root{"
        f"--bg:{colors.background};--surface:{colors.surface};--text:{colors.text};"
        f"--muted:{colors.muted};--accent:{colors.accent};--accent-2:{colors.accent_2};"
        f"--line:{colors.line};--on-accent:{on_accent};--accent-ink:{accent_ink};"
        f"--ink:{colors.text};--paper:{colors.background};"
        f"--font-h:{FONTS[theme.fonts.heading][1]};--font-b:{FONTS[theme.fonts.body][1]};"
        f"--k:{SPACING[theme.spacing]};--r-sm:{r_sm};--r-lg:{r_lg};"
        f"--container:{CONTAINER[theme.container]};"
        "}"
    )


def is_dark(spec: SiteSpec) -> bool:
    return _luminance(spec.theme.colors.background) < 0.2


def csp_hash(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


def _normalize(text: str) -> str:
    # The HTML parser turns CR LF into LF before a hash is checked: hash what it sees.
    return text.replace("\r\n", "\n").replace("\r", "\n")


@lru_cache(maxsize=32)
def asset_text(name: str) -> str:
    path = (ASSETS_DIR / name).resolve()
    if ASSETS_DIR not in path.parents:
        raise ValueError("asset outside the assets directory")
    return _normalize(path.read_text(encoding="utf-8"))


def json_ld(spec: SiteSpec) -> str:
    biz, template = spec.business, get_template(spec.category)
    data: dict = {"@context": "https://schema.org", "@type": template.schema_type,
                  "name": biz.name}
    if spec.meta.description:
        data["description"] = spec.meta.description
    if biz.address or biz.city:
        data["address"] = {k: v for k, v in {
            "@type": "PostalAddress", "streetAddress": biz.address,
            "addressLocality": biz.city, "addressRegion": biz.region,
            "addressCountry": "UA"}.items() if v}
    if biz.phones:
        data["telephone"] = biz.phones[0]
    if biz.emails:
        data["email"] = biz.emails[0]
    if biz.lat is not None and biz.lon is not None:
        data["geo"] = {"@type": "GeoCoordinates", "latitude": biz.lat, "longitude": biz.lon}
    same_as = [s.url for s in biz.socials if s.url.startswith("http")]
    if same_as:
        data["sameAs"] = same_as
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


# ---------- content checks ----------

def _resolved_actions(spec: SiteSpec, actions, rendered: set) -> bool:
    return any(_resolve(spec, a, rendered) for a in actions)


def has_content(spec: SiteSpec, section, assets: dict) -> bool:
    """Whether a section has something to show to a client (public mode)."""
    c, biz = section.content, spec.business
    kind = section.type
    if kind == "hero":
        return True
    if kind == "about":
        return bool(c.lede or c.body or c.facts or c.image in assets or c.image_2 in assets)
    if kind in ("services", "menu", "pricing", "advantages", "testimonials", "faq"):
        return bool(c.items)
    if kind == "gallery":
        return any(item.image in assets for item in c.images)
    if kind == "team":
        return bool(c.members)
    if kind == "cta":
        return bool(c.heading or c.text)
    if kind == "contact":
        return bool(biz.phones or biz.emails or biz.address or biz.socials or biz.hours
                    or c.note)
    if kind == "location":
        return bool(biz.address or c.directions or biz.lat is not None or c.image in assets)
    if kind == "booking":
        return bool(c.note or biz.phones or biz.socials or biz.emails)
    return True


def _resolve(spec: SiteSpec, action, rendered: set) -> Optional[dict]:
    biz = spec.business
    kind = action.kind
    if kind == "call" and biz.phones:
        return {"href": "tel:" + biz.phones[0], "label": action.label or "Зателефонувати",
                "icon": "phone", "external": False, "kind": kind}
    if kind == "email" and biz.emails:
        return {"href": "mailto:" + biz.emails[0], "label": action.label or "Написати",
                "icon": "mail", "external": False, "kind": kind}
    if kind == "messenger" and biz.socials:
        social = biz.socials[0]
        return {"href": social.url, "label": action.label or (
            "Написати в " + PLATFORM_LABELS.get(social.platform, "")).strip(),
                "icon": social.platform if social.platform in PLATFORM_ICONS else "chat",
                "external": social.url.startswith("http"), "kind": kind}
    if kind == "section" and action.target in rendered:
        return {"href": "#" + action.target, "label": action.label or "Детальніше",
                "icon": "", "external": False, "kind": kind}
    if kind == "link" and action.target:
        return {"href": action.target, "label": action.label or "Детальніше",
                "icon": "arrow-up-right", "external": True, "kind": kind}
    return None


MISSING = {"call": "Додайте телефон для кнопки «{label}»",
           "email": "Додайте e-mail для кнопки «{label}»",
           "messenger": "Додайте месенджер чи соцмережу для кнопки «{label}»",
           "section": "Кнопка «{label}» веде на приховану або видалену секцію"}


# ---------- visual editing attributes (editable preview only) ----------

class EditMap:
    """Where each content object of the rendered spec sits: id(object) -> (section id,
    path prefix, field definitions). Templates get the same Pydantic objects, so
    ed(item, "title") knows it is "<section>:items.2.title" without changing templates'
    data. Disabled (every helper returns "") unless the preview is editable."""

    def __init__(self, sections, enabled: bool):
        self.enabled = enabled
        self.paths: dict[int, tuple[str, str, dict]] = {}
        self.actions: dict[int, tuple[str, str]] = {}
        if not enabled:
            return
        for section in sections:
            fields = field_map(section.type)
            content = section.content
            self.paths[id(content)] = (section.id, "", fields)
            for f in fields.values():
                value = getattr(content, f.key, None)
                if f.kind == "action" and value is not None:
                    self.actions[id(value)] = (section.id, f.key)
                elif f.kind == "list":
                    subs = {sub.key: sub for sub in f.item}
                    for index, item in enumerate(value or []):
                        self.paths[id(item)] = (section.id, f"{f.key}.{index}.", subs)

    @staticmethod
    def _attrs(pairs) -> Markup:
        return Markup("".join(f' {name}="{escape(value)}"' for name, value in pairs))

    def text(self, obj, key: str) -> Markup:
        """data-ps-edit on an element showing one text field (inline editing)."""
        if not self.enabled or obj is None:
            return Markup("")
        if id(obj) in self.actions and key == "label":
            sid, path = self.actions[id(obj)]
            return self._attrs([("data-ps-edit", f"{sid}:{path}.label"), ("data-ps-max", 40)])
        entry = self.paths.get(id(obj))
        if not entry or key not in entry[2] or entry[2][key].kind not in ("text", "textarea"):
            return Markup("")
        sid, prefix, fields = entry
        pairs = [("data-ps-edit", f"{sid}:{prefix}{key}"),
                 ("data-ps-max", fields[key].max_length)]
        if fields[key].kind == "textarea":
            pairs.append(("data-ps-multi", "1"))
        return self._attrs(pairs)

    def wrapped(self, obj, key: str) -> Markup:
        """The value itself; in the editable preview wrapped in an editable <span>."""
        value = getattr(obj, key, "") or ""
        attrs = self.text(obj, key)
        if not attrs:
            return escape(value)
        return Markup(f'<span class="ps-t"{attrs}>{escape(value)}</span>')

    def action(self, obj) -> Markup:
        if not self.enabled or obj is None or id(obj) not in self.actions:
            return Markup("")
        sid, path = self.actions[id(obj)]
        return self._attrs([("data-ps-action", f"{sid}:{path}")])

    def image(self, obj, key) -> Markup:
        if not self.enabled or obj is None or not key:
            return Markup("")
        entry = self.paths.get(id(obj))
        if not entry or key not in entry[2] or entry[2][key].kind != "image":
            return Markup("")
        return self._attrs([("data-ps-img", f"{entry[0]}:{entry[1]}{key}")])

    def placeholder(self, section, key: str) -> Markup:
        """What a click on a "Додайте…" hint does: edit a text field, pick a photo, add
        a photo to a gallery, open a list, or open the business data."""
        if not self.enabled:
            return Markup("")
        f = field_map(section.type).get(key)
        if f is None:
            return self._attrs([("data-ps-ph", "business")])
        if f.kind == "image":
            return self._attrs([("data-ps-ph", "image"), ("data-ps-img", f"{section.id}:{key}")])
        if f.kind == "list":
            if f.item and f.item[0].kind == "image":  # a list of photos (gallery)
                return self._attrs([("data-ps-ph", "image-add"),
                                    ("data-ps-list", f"{section.id}:{key}")])
            return self._attrs([("data-ps-ph", "list"), ("data-ps-list", f"{section.id}:{key}")])
        return self._attrs([("data-ps-ph", "field"), ("data-ps-path", f"{section.id}:{key}")])


# ---------- environment ----------

@lru_cache(maxsize=1)
def environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(enabled_extensions=("html",), default=True),
        undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True,
    )
    env.filters.update(phone=phone_display, paras=paragraphs, initials=initials)
    env.globals.update(icon=icon, groups=groups, place_text=place_text,
                       platform_labels=PLATFORM_LABELS,
                       platform_icons=PLATFORM_ICONS)
    return env


def section_templates(design_key: str, section_type: str) -> list[str]:
    return [f"designs/{design_key}/sections/{section_type}.html",
            f"common/sections/{section_type}.html"]


def part_templates(design_key: str, part: str) -> list[str]:
    return [f"designs/{design_key}/{part}.html", f"common/{part}.html"]


def render_site(spec: SiteSpec, *, mode: str = "preview",
                assets: Optional[dict] = None, img_src: str = "'self'",
                settle: bool = False, now: Optional[datetime] = None,
                asset_lookup: Optional[Callable[[int], Optional[AssetRef]]] = None,
                editable: bool = False) -> RenderResult:
    """HTML of the whole site. `assets` maps asset id -> AssetRef (images of this demo);
    `img_src` is the CSP source allowed for them (the app's origin). `editable` (preview
    mode only) adds the visual editing layer."""
    if mode not in MODES:
        raise ValueError("unknown render mode")
    if editable and mode != "preview":
        raise ValueError("only the editor preview is editable")
    assets = dict(assets or {})
    preview = mode == "preview"
    inline = mode != "export"
    design, template = get_design(spec.design_system), get_template(spec.category)

    visible = spec.visible_sections()
    rendered_sections, skipped = [], []
    for section in visible:
        if preview or has_content(spec, section, assets):
            rendered_sections.append(section)
        else:
            skipped.append(section.id)
    rendered_ids = {s.id for s in rendered_sections}

    def action(a) -> Optional[dict]:
        if a is None or a.kind == "none":
            return None
        resolved = _resolve(spec, a, rendered_ids)
        if resolved:
            return resolved
        if preview and a.kind in MISSING:
            return {"href": "", "missing": MISSING[a.kind].format(label=a.label or "Кнопка")}
        return None

    def image(asset_id) -> Optional[AssetRef]:
        if asset_id is None:
            return None
        ref = assets.get(asset_id)
        if ref is None and asset_lookup is not None:
            ref = asset_lookup(asset_id)
        return ref

    def placeholder(section, key: str) -> str:
        if not preview:
            return ""
        texts = dict(SECTION_TYPES[section.type].placeholders)
        texts.update(preset_placeholders(section.preset))
        return texts.get(key, "")

    def anim(section) -> Markup:
        a = section.animation
        effect = a.effect if spec.animation.enabled else "none"
        return Markup(
            f'data-anim="{effect}" data-dur="{a.duration}" '
            f'data-stagger="{1 if a.stagger else 0}" data-delay="{int(a.delay)}" '
            f'data-hover="{a.hover if spec.animation.hover else "none"}"')

    def section_class(section) -> str:
        st = section.settings
        return (f"sec sec--{section.type} v-{section.variant} bg-{st.background} "
                f"al-{st.align} wd-{st.width} pad-{st.spacing} cols-{st.columns}"
                + ("" if st.show_heading else " no-head")
                + (f" pre-{section.preset}" if section.preset else ""))

    hero = next((s for s in rendered_sections if s.type == "hero"), None)
    header_cta = None
    if hero:
        header_cta = _resolve(spec, hero.content.primary, rendered_ids)
    if header_cta is None and spec.business.phones:
        header_cta = _resolve(spec, _CallAction(), rendered_ids)
    nav = [s for s in rendered_sections if s.in_nav and SECTION_TYPES[s.type].nav]
    edits = EditMap(rendered_sections, editable)

    css_parts = [asset_text("core.css"), asset_text(f"designs/{design.key}.css"),
                 theme_css(spec)]
    if editable:
        css_parts.append(asset_text("editor.css"))
    css = _normalize("\n".join(css_parts))
    scripts = [asset_text("runtime.js")] + [asset_text(name) for name in design.scripts]
    if editable:
        scripts.append(asset_text("editor.js"))
    ld = json_ld(spec)
    script_hashes = " ".join(csp_hash(s) for s in scripts + [ld])
    style_hash = csp_hash(css)
    base_policy = (f"default-src 'none'; style-src {style_hash}; script-src {script_hashes}; "
                   f"img-src {img_src} data:; base-uri 'none'; form-action 'none'")
    html_classes = " ".join(filter(None, [
        f"btn-{spec.components.button}", f"card-{spec.components.card}",
        f"hdr-{spec.components.header}", f"ftr-{spec.components.footer}",
        f"r-{spec.theme.radius}", f"gap-{spec.theme.spacing}",
        "theme-dark" if is_dark(spec) else "theme-light",
        "smooth" if spec.animation.smooth_scroll else "",
        "" if spec.animation.hover else "no-hover",
        "" if spec.animation.enabled else "anim-off",
        f"m-{spec.responsive.mobile_menu}", f"mcol-{spec.responsive.mobile_columns}",
        "reduce-decor" if spec.responsive.reduce_decor else "",
        "has-callbar" if spec.responsive.call_bar and spec.business.phones else "",
        "ps-visual" if editable else "",
    ]))
    context = {
        "site": spec, "biz": spec.business, "meta": spec.meta, "design": design,
        "template": template, "mode": mode, "preview": preview,
        "sections": rendered_sections, "nav": nav, "header_cta": header_cta,
        "css": Markup(css), "scripts": [Markup(s) for s in scripts], "jsonld": Markup(ld),
        "csp_meta": base_policy, "html_classes": html_classes, "settle": settle,
        "year": (now or datetime.now(timezone.utc)).year, "map_url": map_url(spec.business),
        "action": action, "image": image, "placeholder": placeholder, "anim": anim,
        "section_class": section_class, "section_templates": section_templates,
        "part_templates": part_templates, "has_content": lambda s: has_content(spec, s, assets),
        "inline": inline, "editable": editable,
        "ed": edits.text, "edt": edits.wrapped, "ea": edits.action, "ei": edits.image,
        "ep": edits.placeholder,
        "section_label": lambda s: SECTION_TYPES[s.type].label,
    }
    html = environment().get_template("page.html").render(**context)
    return RenderResult(html=html, csp=base_policy + "; frame-ancestors 'self'",
                        sections=[s.id for s in rendered_sections], skipped=skipped,
                        css=css, js="\n;\n".join(scripts))


class _CallAction:
    kind = "call"
    label = "Зателефонувати"
    target = ""
