"""Generation of a site_spec from a business card, a category template and a design.

What goes into a demo comes only from the database: the name, category, city, address,
live contacts (phones, e-mails, social profiles) and the business's OpenStreetMap tags
(opening hours, description, cuisine, amenities). Nothing is invented: no reviews,
prices, people, hours or addresses. Sections that need such content are created empty;
the editor preview shows placeholders ("Додайте ...") and a published site skips them.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Business, Category, Contact
from app.models.business import ContactType
from app.services.contacts.social import social_platform
from app.services.crm.contacts import LIVE, sort_key
from app.services.demo_studio import osm
from app.services.demo_studio.designs import Design, get_design
from app.services.demo_studio.recipes import (
    SectionRecipe,
    Template,
    get_template,
    suggest_for,
)
from app.services.demo_studio.sections import SECTION_KEYS, SECTION_TYPES
from app.services.demo_studio.spec import (
    BusinessInfo,
    HoursRow,
    SiteSpec,
    SocialLink,
    load_spec,
    spec_json,
)

GENERATOR = "Prospect Studio"
FALLBACK_TEMPLATE = "shop"
PLATFORM_LABELS = {
    "instagram": "Instagram", "facebook": "Facebook", "telegram": "Telegram",
    "tiktok": "TikTok", "viber": "Viber", "whatsapp": "WhatsApp", "youtube": "YouTube",
    "linkedin": "LinkedIn", "x": "X", "threads": "Threads", "other": "Посилання",
}
_HANDLE_PLATFORMS = ("instagram", "telegram", "tiktok", "x", "threads")
SOCIAL_TYPES = {ContactType.INSTAGRAM: "instagram", ContactType.FACEBOOK: "facebook",
                ContactType.TELEGRAM: "telegram", ContactType.TIKTOK: "tiktok"}
# Short default titles (navigation) of sections added by hand.
DEFAULT_TITLES = {
    "hero": "Головна", "about": "Про нас", "services": "Послуги", "menu": "Меню",
    "pricing": "Прайс", "gallery": "Галерея", "team": "Команда", "advantages": "Переваги",
    "testimonials": "Відгуки", "faq": "Питання", "cta": "Заклик до дії",
    "contact": "Контакти", "location": "Локація", "booking": "Запис",
}
DEFAULT_BACKGROUNDS = {"cta": "accent", "booking": "muted"}
# Section types whose heading follows the design's alignment (centred in Apple Glass and
# Premium Dark); text-and-photo sections always start on the left.
ALIGNABLE = ("services", "menu", "pricing", "gallery", "team", "advantages", "testimonials",
             "faq", "cta", "contact")
FACT_PRESETS = ("features", "amenities", "benefits")


@dataclass
class Snapshot:
    """What the database knows about a business, ready for BusinessInfo."""
    info: dict
    description: str = ""
    category_slug: Optional[str] = None
    category_name: Optional[str] = None
    suggested_template: Optional[str] = None
    skipped: list = field(default_factory=list)


def social_label(platform: str, url: str) -> str:
    if platform in _HANDLE_PLATFORMS:
        segment = urlsplit(url).path.strip("/").split("/")[-1] if "://" in url else ""
        if segment:
            return "@" + segment.lstrip("@")[:58]
    return PLATFORM_LABELS.get(platform, "Посилання")


def _valid(model, data: dict):
    try:
        return model.model_validate(data).model_dump(mode="json")
    except ValidationError:
        return None


def business_snapshot(db: Session, business: Business) -> Snapshot:
    """A copy of the business data for a demo. Values that do not pass the spec
    validation (an implausible phone, an odd link) are skipped, never "fixed"."""
    contacts = sorted(db.scalars(select(Contact).where(
        Contact.business_id == business.id, LIVE)).all(), key=sort_key)
    phones, emails, socials, skipped = [], [], [], []
    for contact in contacts:
        value = contact.value_normalized
        if contact.type == ContactType.PHONE:
            target = phones
            item = _valid(BusinessInfo, {"name": "x", "phones": [value]})
            value = item["phones"][0] if item else None
        elif contact.type == ContactType.EMAIL:
            target = emails
            item = _valid(BusinessInfo, {"name": "x", "emails": [value]})
            value = item["emails"][0] if item else None
        else:
            target = socials
            platform = SOCIAL_TYPES.get(contact.type) or social_platform(value) or "other"
            value = _valid(SocialLink, {"platform": platform, "url": value,
                                        "label": social_label(platform, value)})
        if value is None:
            skipped.append(contact.value_normalized)
        elif value not in target:
            target.append(value)

    category = db.get(Category, business.category_id) if business.category_id else None
    tags = osm.merged_tags(source.raw for source in business.sources)
    hours = [row for row in (_valid(HoursRow, r) for r in
                             osm.parse_opening_hours(tags.get("opening_hours"))) if row]
    info = {
        "id": business.id, "name": business.name,
        "category": category.name_uk if category else "",
        "city": business.city_name or "", "region": business.region_name or "",
        "address": business.address or "",
        "phones": phones[:5], "emails": emails[:3], "socials": socials[:10],
        "hours": hours, "hours_source": osm.SOURCE if hours else "",
        "facts": osm.facts_from_tags(tags),
        "lat": business.lat, "lon": business.lon,
    }
    info = BusinessInfo.model_validate(info).model_dump(mode="json")
    slug = category.slug if category else None
    return Snapshot(
        info=info, description=osm.description(tags), category_slug=slug,
        category_name=category.name_uk if category else None,
        suggested_template=suggest_for(slug, category.name_uk if category else None,
                                       business.name),
        skipped=skipped,
    )


# ---------- building the spec ----------

def theme_for(design: Design, palette: Optional[str] = None) -> dict:
    key = palette if palette in design.palettes else design.default_palette
    return {
        "palette": key, "colors": design.palettes[key].colors(),
        "fonts": {"heading": design.fonts[0], "body": design.fonts[1]},
        "spacing": design.spacing, "radius": design.radius, "container": design.container,
    }


def animation_for(design: Design, section_type: str) -> dict:
    return {"effect": design.effects.get(section_type, design.effect), "stagger": True,
            "duration": design.duration, "delay": 0, "hover": design.hover}


def align_for(design: Design, section_type: str) -> str:
    return design.align if section_type in ALIGNABLE else "start"


def variant_for(design: Design, section_type: str, recipe_variant: Optional[str] = None) -> str:
    variants = SECTION_TYPES[section_type].variant_keys
    for candidate in (recipe_variant, design.variants.get(section_type)):
        if candidate in variants:
            return candidate
    return variants[0]


def contact_actions(info: dict, label: str = "Зателефонувати") -> tuple[dict, dict]:
    """Buttons of a booking block: only channels the business really has."""
    channels = []
    if info.get("phones"):
        channels.append({"kind": "call", "label": label})
    if info.get("socials"):
        first = info["socials"][0]
        channels.append({"kind": "messenger",
                         "label": f"Написати в {PLATFORM_LABELS.get(first['platform'], '')}"
                         .strip() if first["platform"] != "other" else "Написати"})
    if info.get("emails"):
        channels.append({"kind": "email", "label": "Написати на e-mail"})
    none = {"kind": "none", "label": "", "target": ""}
    primary = channels[0] if channels else none
    secondary = channels[1] if len(channels) > 1 else none
    return ({**none, **primary}, {**none, **secondary})


def resolve_cta(target: str, label: str, info: dict, ids: set) -> dict:
    """A template's hero button -> an action that works with the data we have."""
    if target == "call":
        if info.get("phones"):
            return {"kind": "call", "label": label, "target": ""}
        target = "booking" if "booking" in ids else "contact"
        label = "Контакти" if target == "contact" else label
    if target in ids:
        return {"kind": "section", "label": label, "target": target}
    if "contact" in ids:
        return {"kind": "section", "label": "Контакти", "target": "contact"}
    return {"kind": "none", "label": "", "target": ""}


def _content(section_type: str, preset: Optional[str], heading: str, info: dict,
             template: Template, description: str, ids: set, *, use_facts: bool) -> dict:
    name, city = info["name"], info.get("city") or ""
    if section_type == "hero":
        primary = resolve_cta(template.primary.target, template.primary.label, info, ids)
        secondary = resolve_cta(template.secondary.target, template.secondary.label, info, ids)
        if secondary == primary:
            secondary = {"kind": "none", "label": "", "target": ""}
        eyebrow = " · ".join(filter(None, [template.singular, city]))
        return {"eyebrow": eyebrow, "title": name, "primary": primary, "secondary": secondary,
                "show_facts": True}
    content: dict = {"heading": heading} if "heading" in _fields(section_type) else {}
    if section_type == "about" and preset is None:
        content["lede"] = description
        cuisine = next((f for f in info.get("facts", []) if f["key"] == "cuisine"), None)
        if cuisine:
            content["facts"] = [{"label": "Кухня",
                                 "value": cuisine["label"].split(":", 1)[-1].strip()}]
    elif section_type == "advantages" and use_facts:
        content["items"] = [{"title": f["label"], "text": "", "icon": osm.fact_icon(f["key"])}
                            for f in info.get("facts", []) if f["key"] != "cuisine"]
    elif section_type == "booking":
        content["primary"], content["secondary"] = contact_actions(info, template.booking_label)
    elif section_type == "cta":
        content["heading"] = "Чекаємо на вас"
        content["primary"], content["secondary"] = contact_actions(info, template.booking_label)
    elif section_type == "contact":
        content.update({"show_hours": True, "show_map": True, "show_socials": True})
    elif section_type == "location":
        content["show_map"] = True
    return content


def _fields(section_type: str) -> set:
    return {f.key for f in SECTION_TYPES[section_type].fields}


def _section(recipe: SectionRecipe, order: int, design: Design, content: dict) -> dict:
    return {
        "id": recipe.id, "type": recipe.type, "title": recipe.title,
        "visible": True, "in_nav": recipe.in_nav and SECTION_TYPES[recipe.type].nav,
        "order": order, "variant": variant_for(design, recipe.type, recipe.variant),
        "preset": recipe.preset,
        "settings": {"background": DEFAULT_BACKGROUNDS.get(recipe.type, "default"),
                     "align": align_for(design, recipe.type)},
        "animation": animation_for(design, recipe.type),
        "content": content,
    }


def generate_spec(snapshot: Snapshot, template_key: str, design_key: str,
                  palette: Optional[str] = None, now: Optional[datetime] = None) -> SiteSpec:
    template, design = get_template(template_key), get_design(design_key)
    info = snapshot.info
    ids = {recipe.id for recipe in template.sections}
    facts_target = next((r.id for r in template.sections
                         if r.type == "advantages" and r.preset in FACT_PRESETS), None)
    sections = []
    for order, recipe in enumerate(template.sections, start=1):
        content = _content(recipe.type, recipe.preset, recipe.heading, info, template,
                           snapshot.description, ids, use_facts=recipe.id == facts_target)
        sections.append(_section(recipe, order, design, content))
    city = info.get("city") or ""
    title = f"{info['name']} — {template.singular}" + (f", {city}" if city else "")
    description = snapshot.description or (
        f"{template.singular} «{info['name']}»" + (f", {city}" if city else "")
        + ": контакти, адреса й як нас знайти.")
    spec = {
        "schema_version": 1,
        "meta": {"title": title[:120], "description": description[:300], "language": "uk",
                 "generator": GENERATOR,
                 "generated_at": (now or datetime.now(timezone.utc)).isoformat(),
                 "show_demo_note": True},
        "business": info,
        "category": template.key, "design_system": design.key,
        "theme": theme_for(design, palette),
        "components": dict(design.components), "animation": dict(design.animation),
        "responsive": {"mobile_menu": "drawer", "call_bar": bool(info.get("phones")),
                       "mobile_columns": 1, "reduce_decor": True},
        "sections": sections,
    }
    return load_spec(spec)


def pick_template(snapshot: Snapshot, requested: Optional[str]) -> str:
    return requested or snapshot.suggested_template or FALLBACK_TEMPLATE


def unique_id(base: str, existing: set) -> str:
    base = base[:36]
    if base not in existing:
        return base
    number = 2
    while f"{base}-{number}" in existing:
        number += 1
    return f"{base}-{number}"


def new_section(spec: SiteSpec, section_type: str, *, after: Optional[str] = None,
                title: Optional[str] = None) -> tuple[SiteSpec, str]:
    """Add a section of a type (after the section `after`, or before Contacts / at the end).

    Returns the new spec and the id of the added section."""
    if section_type not in SECTION_KEYS:
        raise ValueError("Невідомий тип секції")
    if section_type == "hero" and any(s.type == "hero" for s in spec.sections):
        raise ValueError("Секція Hero вже є: вона може бути лише одна")
    design, template = get_design(spec.design_system), get_template(spec.category)
    data = spec_json(spec)
    existing = {s["id"] for s in data["sections"]}
    section_id = unique_id(section_type, existing)
    heading = title or DEFAULT_TITLES[section_type]
    content = _content(section_type, None, heading, data["business"], template, "",
                       existing, use_facts=False)
    recipe = SectionRecipe(section_id, section_type, (title or DEFAULT_TITLES[section_type])[:60],
                           heading, None, None, SECTION_TYPES[section_type].nav)
    section = _section(recipe, 0, design, content)
    sections = data["sections"]
    position = len(sections)
    if section_type == "hero":
        position = 0
    elif after and after in existing:
        position = next(i for i, s in enumerate(sections) if s["id"] == after) + 1
    elif sections and sections[-1]["type"] == "contact":
        position = len(sections) - 1
    sections.insert(position, section)
    for number, item in enumerate(sections, start=1):
        item["order"] = number
    return load_spec(data), section_id


def restyle(spec: SiteSpec, design_key: str, palette: Optional[str] = None) -> SiteSpec:
    """Switch the design system: theme, components, animation and layout variants
    follow the new design; content, business data and section order stay."""
    design, template = get_design(design_key), get_template(spec.category)
    recipes = {recipe.id: recipe for recipe in template.sections}
    data = spec_json(spec)
    data["design_system"] = design.key
    data["theme"] = theme_for(design, palette)
    data["components"] = dict(design.components)
    data["animation"] = dict(design.animation)
    for section in data["sections"]:
        recipe = recipes.get(section["id"])
        recipe_variant = recipe.variant if recipe and recipe.type == section["type"] else None
        section["variant"] = variant_for(design, section["type"], recipe_variant)
        section["animation"] = animation_for(design, section["type"])
        section["settings"]["align"] = align_for(design, section["type"])
    return load_spec(data)
