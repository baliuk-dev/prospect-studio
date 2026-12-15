"""A new format-2 demo from a template version and the business card.

Like the old generator, nothing is invented: the content comes only from the business data
(name, city, contacts, OpenStreetMap description and facts). Sections that need prices,
reviews, people or hours the database does not have are created empty; the editor preview
shows "Додайте ..." and the public page skips them.
"""
from datetime import datetime, timezone
from typing import Optional

from app.services.demo_studio.generator import Snapshot as BusinessSnapshot, contact_actions
from app.services.demo_studio.spec import spec_json
from app.services.demo_studio2.spec2 import check_against, load
from app.services.template_library.snapshot import Snapshot

GENERATOR = "Prospect Studio · бібліотека шаблонів"


def _content(kind: str, info: dict, description: str) -> dict:
    name, city = info["name"], info.get("city") or ""
    if kind == "hero":
        primary, secondary = contact_actions(info)
        return {"eyebrow": city, "title": name, "primary": primary, "secondary": secondary, "show_facts": True}
    if kind == "about":
        return {"lede": description}
    if kind == "contact":
        return {"show_hours": True, "show_map": True, "show_socials": True}
    if kind == "location":
        return {"show_map": True}
    if kind in ("booking", "cta"):
        primary, secondary = contact_actions(info)
        return {"primary": primary, "secondary": secondary}
    return {}


def section_for(slot: dict, order: int, info: dict, description: str) -> dict:
    from app.services.demo_studio.generator import DEFAULT_TITLES
    title = (slot.get("title") or {}).get("uk") or DEFAULT_TITLES.get(slot["type"], slot["slot"])
    return {"id": slot["slot"].replace("_", "-"), "slot": slot["slot"], "type": slot["type"],
            "variant": slot["variant"], "title": title[:60],
            "visible": True, "in_nav": slot["type"] not in ("hero", "cta"), "order": order,
            "content": _content(slot["type"], info, description)}


def new_spec(snapshot: Snapshot, business: BusinessSnapshot, *, palette: Optional[str] = None,
             category: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    manifest = snapshot.manifest()
    info = business.info
    key = palette if palette in manifest["palettes"] else manifest["default_palette"]
    chosen = manifest["palettes"][key]
    scene = manifest.get("scene")
    city = info.get("city") or ""
    spec = {
        "schema_version": 2,
        "library": snapshot.ref.to_dict(),
        "meta": {"title": (info["name"] + (f", {city}" if city else ""))[:120],
                 "description": (business.description or f"«{info['name']}»" + (f", {city}" if city else "")
                                 + ": контакти, адреса й як нас знайти.")[:300],
                 "language": "uk", "generator": GENERATOR,
                 "generated_at": (now or datetime.now(timezone.utc)).isoformat(), "show_demo_note": True},
        "business": info,
        "category": category if category in manifest["categories"] else manifest["categories"][0],
        "theme": {"palette": key, "colors": dict(chosen["colors"]), "extra": dict(chosen.get("extra", {}))},
        "motion": {"enabled": True, "intensity": manifest["motion"].get("default_intensity", "normal")},
        "scene": {"enabled": bool(scene), "quality": "auto", "params": {}},
        "responsive": {"mobile_menu": "drawer", "call_bar": bool(info.get("phones")), "mobile_columns": 1,
                       "reduce_decor": True},
        "sections": [section_for(slot, n, info, business.description)
                     for n, slot in enumerate(manifest["sections"], start=1)],
    }
    model = load(spec)
    check_against(model, manifest)
    return spec_json(model)
