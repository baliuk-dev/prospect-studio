"""Version history helpers (stage 10): content hash of a spec and a short Ukrainian
description of what a save changed ("Зміна секції «Меню»", "Зміна фотографій", ...).

Pure functions on spec dicts (as stored in site_spec), no database access. The hash
function is duplicated in migration 0007 (migrations must not import app code): keep
them identical.
"""
import hashlib
import json
from typing import Optional

from app.services.demo_studio.sections import SECTION_TYPES, image_paths

NOTE_MAX = 200


def content_hash(spec: Optional[dict]) -> str:
    """sha256 of the spec without business.id (merging duplicates changes only the id)."""
    data = dict(spec) if isinstance(spec, dict) else {}
    if isinstance(data.get("business"), dict):
        data["business"] = {k: v for k, v in data["business"].items() if k != "id"}
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sections(spec: dict) -> dict:
    return {s.get("id"): s for s in spec.get("sections") or [] if isinstance(s, dict)}


def _title(section: dict) -> str:
    kind = SECTION_TYPES.get(section.get("type"))
    return str(section.get("title") or (kind.label if kind else section.get("id")))


def _without_images(section: dict) -> dict:
    """Section content with image ids blanked (to tell a photo change from a text one)."""
    content = json.loads(json.dumps(section.get("content") or {}))
    if section.get("type") in SECTION_TYPES:
        for path in image_paths(section["type"]):
            if len(path) == 1:
                content.pop(path[0], None)
                continue
            for item in content.get(path[0]) or []:
                if isinstance(item, dict):
                    item.pop(path[1], None)
    return {**section, "content": content}


def _quote(titles: list[str]) -> str:
    return ", ".join(f"«{t}»" for t in titles[:2]) + (" та інших" if len(titles) > 2 else "")


def describe_changes(old: Optional[dict], new: dict, design_label=None) -> str:
    """One line for the version list. design_label: key -> label of a design system."""
    old = old or {}
    parts: list[str] = []
    if old.get("design_system") != new.get("design_system"):
        label = design_label(new.get("design_system")) if design_label else None
        parts.append(f"Зміна дизайн-системи на «{label}»" if label else
                     "Зміна дизайн-системи")
    if old.get("category") != new.get("category"):
        parts.append("Зміна шаблону")

    before, after = _sections(old), _sections(new)
    added = [_title(s) for key, s in after.items() if key not in before]
    removed = [_title(s) for key, s in before.items() if key not in after]
    if added:
        parts.append(("Додано секцію " if len(added) == 1 else "Додано секції ")
                     + _quote(added))
    if removed:
        parts.append(("Видалено секцію " if len(removed) == 1 else "Видалено секції ")
                     + _quote(removed))
    common = [key for key in after if key in before]
    order_before = [key for key in before if key in after]
    if common != order_before:
        parts.append("Зміна порядку секцій")
    photos, edited, shown = [], [], []
    for key in common:
        a, b = before[key], after[key]
        if a.get("visible") != b.get("visible"):
            shown.append(("Показано" if b.get("visible") else "Приховано") + f" секцію "
                         f"«{_title(b)}»")
        strip = {"order", "visible"}
        a_rest = {k: v for k, v in a.items() if k not in strip}
        b_rest = {k: v for k, v in b.items() if k not in strip}
        if a_rest == b_rest:
            continue
        if _without_images(a_rest) == _without_images(b_rest):
            photos.append(_title(b))
        else:
            edited.append(_title(b))
    parts.extend(shown[:2])
    if edited:
        parts.append(("Зміна секції " if len(edited) == 1 else "Зміна секцій ")
                     + _quote(edited))
    if photos:
        parts.append("Зміна фотографій" + (f" у секції «{photos[0]}»" if len(photos) == 1
                                           else ""))

    theme_a, theme_b = old.get("theme") or {}, new.get("theme") or {}
    if (theme_a.get("palette"), theme_a.get("colors")) != (theme_b.get("palette"),
                                                           theme_b.get("colors")):
        parts.append("Зміна кольорів")
    if theme_a.get("fonts") != theme_b.get("fonts"):
        parts.append("Зміна шрифтів")
    rest_a = {k: v for k, v in theme_a.items() if k not in ("palette", "colors", "fonts")}
    rest_b = {k: v for k, v in theme_b.items() if k not in ("palette", "colors", "fonts")}
    if rest_a != rest_b:
        parts.append("Зміна відступів і заокруглень")
    for key, text in (("components", "Зміна компонентів"), ("animation", "Зміна анімацій"),
                      ("responsive", "Зміна мобільної версії"), ("meta", "Зміна SEO")):
        if old.get(key) != new.get(key):
            parts.append(text)
    biz_a = {k: v for k, v in (old.get("business") or {}).items() if k != "id"}
    biz_b = {k: v for k, v in (new.get("business") or {}).items() if k != "id"}
    if biz_a != biz_b:
        parts.append("Оновлення даних бізнесу")

    if not parts:
        return "Збереження змін"
    text = "; ".join(parts[:3]) + ("; інші зміни" if len(parts) > 3 else "")
    return text if len(text) <= NOTE_MAX else text[:NOTE_MAX - 1] + "…"
