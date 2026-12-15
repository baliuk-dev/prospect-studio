"""Stage 7: a lead becomes a personal format-2 demo in one click.

    recommend()  which library template fits the lead: deterministic rules, always with the
                 reason; an unsupported or ambiguous category gets NO recommendation (the
                 person picks by hand, never a guess)
    create()     template (recommended or picked by hand) -> latest released version ->
                 the lead's data transferred -> a NEW demo with version 1. Nothing is
                 invented: what the lead does not have stays empty and the editor preview
                 shows its placeholder ("Додайте ..."). Every transferred value keeps its origin
                 (spec.autofill). A lead that already has demos gets 409 demo_exists unless the
                 person confirmed a new one; an existing demo is never changed.

The demo keeps its own copy of the data (site_spec), pinned to the template id, version and
package hash like every format-2 demo, so later changes of the lead never reach it.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, ValidationAppError
from app.models import Business, Category, Contact, DemoSite
from app.services.crm.common import get_lead
from app.services.crm.contacts import LIVE
from app.services.demo_studio import osm
from app.services.demo_studio.generator import business_snapshot
from app.services.demo_studio.spec import SpecError, spec_json
from app.services.demo_studio2 import library
from app.services.demo_studio2.generate2 import new_spec
from app.services.demo_studio2.service2 import save_new, snapshot_for
from app.services.demo_studio2.spec2 import check_against, load
from app.services.template_library.snapshot import TemplateRef

# ---------- template rules ----------

# Seeded CRM categories (slug) with a template made for them: (template, its category).
BY_SLUG = {
    "cafe": ("noir-cinema", "cafe"),
    "coffee-shop": ("noir-cinema", "coffee_shop"),
    "restaurant": ("noir-cinema", "restaurant"),
    "dentist": ("clinic-pure", "dentistry"),
    "medical-center": ("clinic-pure", "medical_center"),
    "beauty-salon": ("beauty-spa", "beauty_salon"),        # stage 8 (OSM shop=beauty)
}
# Seeded categories no template is made for: no recommendation, not even by the lead's name.
# Hairdressers and barbershops stay manual: beauty-spa is a salon / spa / cosmetology site, a
# barbershop is a different world and a "перукарня" is not always a beauty salon.
UNSUPPORTED = {"barbershop", "hairdresser", "car-service", "car-wash", "hotel",
               "shop", "fitness", "legal", "construction"}
# Custom categories, "other-services" and leads without a category: keywords of the category
# name, then of the lead's name. (prefixes of a word, whole words) -> (template, category).
KEYWORDS = (
    (("кафе", "cafe", "бістро", "їдальн"), (), ("noir-cinema", "cafe")),
    (("кав'ярн", "кавярн", "кофейн", "coffee"), (), ("noir-cinema", "coffee_shop")),
    (("ресторан", "restaurant", "трактир", "корчм", "таверн", "піцер", "pizz", "суші"), (),
     ("noir-cinema", "restaurant")),
    ((), ("бар", "бари", "барі", "bar", "bars", "паб", "паби", "pub", "pubs", "lounge"), ("noir-cinema", "bar")),
    (("стомат", "дент", "dental", "зуб", "ортодонт"), (), ("clinic-pure", "dentistry")),
    (("медич", "медцентр", "клінік", "clinic", "medical", "лікар", "діагност", "поліклін", "амбулатор"), (),
     ("clinic-pure", "medical_center")),
    (("айті", "digital", "діджитал", "веб", "web", "розробк", "програмуван", "software", "софтвер", "tech", "it-"),
     ("it", "іт", "ай-ті", "saas", "devops"), ("aurora-glass", "tech_studio")),
    # stage 8: beauty salons, spa, cosmetology, nails, massage, brows / lashes. "салон" alone is not
    # enough («салон меблів»): «краси» / «краса» as whole words catch «салон / студія краси».
    (("косметолог", "cosmetolog", "beauty", "б'юті", "бюті", "манікюр", "педикюр", "manicure", "nail", "нігт",
      "масаж", "massage", "візаж", "makeup", "make-up", "епіляц", "депіляц", "шугар", "броу", "spa-", "спа-"),
     ("краси", "краса", "spa", "спа", "вії", "брови", "brow", "brows", "lash", "lashes"), ("beauty-spa", "beauty_salon")),
)
# Words that make a match unsafe: a vet "клініка", a pet "кафе" / grooming "салон", aesthetic MEDICINE,
# a spa HOTEL, a barbershop. (A cosmetology "клініка" hits two templates at once: also no guess.)
AMBIGUOUS = ("ветеринар", "вет", "зоо", "естетичн", "готел", "hotel", "барбер", "barber")
LABELS = {"noir-cinema": "кафе, ресторани, бари й кав'ярні", "clinic-pure": "медицина й стоматологія",
          "aurora-glass": "IT, діджитал і технологічні студії", "beauty-spa": "салонів краси, SPA й косметології"}
TITLES = {"noir-cinema": "Noir Cinema", "clinic-pure": "Clinic Pure", "aurora-glass": "Aurora Glass",
          "beauty-spa": "Beauty Spa"}


def _words(text: str) -> list[str]:
    return re.findall(r"[\w'-]+", (text or "").lower().replace("’", "'").replace("ʼ", "'"))


def _keyword_hits(text: str) -> dict:
    """{(template, category): first word that matched} for every rule the text hits."""
    hits = {}
    for word in _words(text):
        for prefixes, exact, target in KEYWORDS:
            if target not in hits and (word in exact or any(word.startswith(p) for p in prefixes)):
                hits[target] = word
    return hits


def _ambiguous_word(text: str) -> Optional[str]:
    # parts of a hyphenated word count too: «spa-готель» is a hotel
    return next((w for w in _words(text) if any(part.startswith(a) for part in w.split("-") for a in AMBIGUOUS)), None)


def recommend(slug: Optional[str], category_name: Optional[str], business_name: Optional[str]) -> dict:
    """{"template", "category", "rule", "reason"}; template None = pick by hand (the reason says why)."""
    shown = f"«{category_name}»" if category_name else ""
    if slug in BY_SLUG:
        template, category = BY_SLUG[slug]
        return {"template": template, "category": category, "rule": "category",
                "reason": f"Категорія ліда {shown} → {TITLES[template]}: шаблон для {LABELS[template]}."}
    if slug in UNSUPPORTED:
        return {"template": None, "category": None, "rule": "category",
                "reason": f"Для категорії {shown} готового шаблону немає (є для: кафе й ресторанів, медицини, IT, "
                          "салонів краси й SPA). "
                          "Оберіть шаблон вручну."}
    for rule, text, where in (("category_keywords", category_name, f"Назва категорії {shown}"),
                              ("name_keywords", business_name, "Назва ліда")):
        hits = _keyword_hits(text or "")
        if not hits:
            continue
        risky = _ambiguous_word(text)
        templates = {t for t, _ in hits}
        if len(templates) > 1 or risky:
            words = ", ".join(f"«{w}»" for w in dict.fromkeys([*hits.values(), *([risky] if risky else [])]))
            return {"template": None, "category": None, "rule": rule,
                    "reason": f"{where}: неоднозначно ({words}) — шаблон не вгадуємо, оберіть вручну."}
        (template, category), word = next(iter(hits.items()))
        return {"template": template, "category": category, "rule": rule,
                "reason": f"{where} містить «{word}» → {TITLES[template]}: шаблон для {LABELS[template]}."}
    return {"template": None, "category": None, "rule": "category",
            "reason": "Категорія й назва ліда не підказують тип бізнесу. Оберіть шаблон вручну."}


def for_lead(db: Session, business: Business) -> dict:
    """recommend() for a lead, checked against what the library really has."""
    category = db.get(Category, business.category_id) if business.category_id else None
    result = recommend(category.slug if category else None, category.name_uk if category else None, business.name)
    rows = {row["id"]: row for row in library.registry().catalog()}
    row = rows.get(result["template"] or "")
    if result["template"] and (row is None or result["category"] not in row["categories"]):
        result = {**result, "template": None, "category": None,
                  "reason": result["reason"] + f" Але шаблону {TITLES[result['template']]} з такою категорією "
                                               "у бібліотеці немає — оберіть вручну."}
    result["version"] = row["version"] if result["template"] else None
    result["options"] = [{"id": r["id"], "title": r["title"]["uk"], "version": r["version"], "tagline": r["tagline"],
                          "for": LABELS.get(r["id"], ", ".join(r["categories"]))} for r in rows.values()]
    return result


# ---------- personalisation ----------

SPECIALITIES = {  # OSM healthcare:speciality -> a service the clinic really names
    "dentist": "Стоматологія", "orthodontics": "Ортодонтія", "general": "Терапія", "paediatrics": "Педіатрія",
    "gynaecology": "Гінекологія", "cardiology": "Кардіологія", "dermatology": "Дерматологія",
    "ophthalmology": "Офтальмологія", "otolaryngology": "Отоларингологія", "neurology": "Неврологія",
    "urology": "Урологія", "endocrinology": "Ендокринологія", "radiology": "Діагностика (радіологія)",
    "surgery": "Хірургія", "physiotherapy": "Фізіотерапія", "psychiatry": "Психіатрія",
    "gastroenterology": "Гастроентерологія", "orthopaedics": "Ортопедія", "oral_surgery": "Хірургічна стоматологія",
    "dental_hygiene": "Професійна гігієна", "implantology": "Імплантація",
}
BEAUTY = {  # stage 8: OSM beauty=* of a salon (shop=beauty) -> a service it really names
    "nails": "Манікюр і педикюр", "hair": "Перукарські послуги", "skin_care": "Догляд за шкірою",
    "cosmetics": "Косметологія", "spa": "SPA-процедури", "massage": "Масаж", "waxing": "Депіляція воском",
    "hair_removal": "Епіляція", "tanning": "Засмага", "make_up": "Макіяж", "makeup": "Макіяж",
    "eyelashes": "Вії", "eyebrows": "Брови", "face": "Догляд за обличчям",
}


def lead_hash(snap) -> str:
    data = {"info": snap.info, "description": snap.description, "category": snap.category_slug}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _origins(db: Session, business: Business, snap, tags: dict) -> tuple[list, list]:
    """(fields with their origin, missing fields) for the transferred business data."""
    info, fields, missing = snap.info, [], []
    contacts = {c.value_normalized: c for c in db.scalars(select(Contact).where(Contact.business_id == business.id, LIVE))}

    def add(path, source, ref=""):
        fields.append({"path": path, "source": source, "ref": ref[:120]})

    add("business.name", "crm", "businesses.name")
    for key, column, label in (("city", "city_name", "місто"), ("region", "region_name", "область"),
                               ("address", "address", "адреса")):
        if info.get(key):
            add(f"business.{key}", "crm", f"businesses.{column}")
        elif key != "region":
            missing.append(label)
    if info.get("category"):
        add("business.category", "category", f"categories.{snap.category_slug}")
    if info.get("lat") is not None:
        add("business.lat/lon", "crm", "businesses.lat/lon")
    for key, label in (("phones", "телефон"), ("emails", "email"), ("socials", "соцмережі")):
        for n, value in enumerate(info.get(key) or []):
            contact = contacts.get(value["url"] if isinstance(value, dict) else value)
            add(f"business.{key}[{n}]", "crm",
                f"contacts#{contact.id} ({contact.source})" if contact else "contacts")
        if not info.get(key):
            missing.append(label)
    if info.get("hours"):
        add("business.hours", "osm", "opening_hours")
    else:
        missing.append("години роботи")
    if snap.description:
        add("опис", "osm", "description:uk" if tags.get("description:uk") else "description")
    else:
        missing.append("опис")
    for n, fact in enumerate(info.get("facts") or []):
        add(f"business.facts[{n}]", "osm", fact["key"])
    return fields, missing


def personalize(spec: dict, snap, tags: dict, fields: list, missing: list, manifest: dict) -> None:
    """Put the lead's real data where the template shows it (in place). Only data the lead has."""
    slots = {s["slot"]: s for s in manifest["sections"]}
    info, facts = snap.info, snap.info.get("facts") or []
    cuisine = next((f for f in facts if f["key"] == "cuisine"), None)
    amenities = [f for f in facts if f["key"] != "cuisine"]
    specialities = [SPECIALITIES[v.strip()] for v in str(tags.get("healthcare:speciality") or "").split(";")
                    if v.strip() in SPECIALITIES]
    beauty = list(dict.fromkeys(BEAUTY[v.strip()] for v in str(tags.get("beauty") or "").split(";") if v.strip() in BEAUTY))
    services, services_ref = (specialities, "healthcare:speciality") if specialities else (beauty, "beauty")
    types = [s["type"] for s in spec["sections"]]
    took_advantages = took_services = False
    for section in spec["sections"]:
        content, kind, slot = section["content"], section["type"], slots.get(section["slot"], {})
        limit = slot.get("max_items") or 12
        path = f"sections.{section['slot']}"
        if kind == "hero":
            title_limit = (slot.get("text_limits") or {}).get("title")
            if title_limit and len(content.get("title") or "") > title_limit:
                content["title"] = ""
                missing.append(f"заголовок (назва довша за {title_limit} симв.)")
            if "about" not in types and snap.description and len(snap.description) <= 400:
                content["subtitle"] = snap.description
                fields.append({"path": f"{path}.subtitle", "source": "osm", "ref": "description"})
        elif kind == "about" and cuisine and not content.get("facts"):
            content["facts"] = [{"label": "Кухня", "value": cuisine["label"].split(":", 1)[-1].strip()[:120]}]
            fields.append({"path": f"{path}.facts", "source": "osm", "ref": "cuisine"})
        elif kind == "advantages" and amenities and not took_advantages:
            took_advantages = True
            content["items"] = [{"title": f["label"][:80], "text": "", "icon": osm.fact_icon(f["key"])}
                                for f in amenities[:limit]]
            fields.append({"path": f"{path}.items", "source": "osm", "ref": ", ".join(f["key"] for f in amenities[:limit])})
        elif kind == "services" and services and not took_services:
            took_services = True
            content["items"] = [{"title": s} for s in services[:limit]]
            fields.append({"path": f"{path}.items", "source": "osm", "ref": services_ref})
    if not took_services and "services" in types:
        missing.append("послуги")
    if not info.get("phones") and not info.get("emails") and not info.get("socials"):
        spec["responsive"]["call_bar"] = False


def build(db: Session, business: Business, choice: dict, *, now: Optional[datetime] = None):
    """(template snapshot, the new spec) for a lead and a chosen template; nothing is saved."""
    registry = library.registry()
    entry = registry.latest(choice["template"])
    snapshot = snapshot_for(TemplateRef(entry.key.id, entry.key.version, entry.package_hash))
    manifest = snapshot.manifest()
    snap = business_snapshot(db, business)
    tags = osm.merged_tags(source.raw for source in business.sources)
    category = choice.get("category") if choice.get("category") in manifest["categories"] else None
    now = now or datetime.now(timezone.utc)
    spec = new_spec(snapshot, snap, category=category, now=now)
    fields, missing = _origins(db, business, snap, tags)
    personalize(spec, snap, tags, fields, missing, manifest)
    spec["autofill"] = {
        "lead_id": business.id, "taken_at": now.isoformat(), "lead_hash": lead_hash(snap),
        "choice": {"template": choice["template"], "rule": choice["rule"], "reason": choice["reason"][:400],
                   "suggested": choice.get("suggested")},
        "fields": fields[:80], "missing": list(dict.fromkeys(missing))[:20],
    }
    model = load(spec)
    check_against(model, manifest)
    return snapshot, spec_json(model)


def create(db: Session, *, business_id: int, template: Optional[str] = None, confirm_new: bool = False,
           title: Optional[str] = None, now: Optional[datetime] = None) -> tuple[DemoSite, dict]:
    business = get_lead(db, business_id)
    rec = for_lead(db, business)
    if template:
        if template not in {o["id"] for o in rec["options"]}:
            raise ValidationAppError(f"Шаблону «{template}» у бібліотеці немає", code="template_not_found")
        choice = {"template": template, "rule": "manual", "suggested": rec["template"],
                  "category": rec["category"] if template == rec["template"] else None,
                  "reason": "Обрано вручну." + (f" Рекомендація: {TITLES.get(rec['template'], rec['template'])}."
                                                if rec["template"] and rec["template"] != template else "")}
        if template == rec["template"]:
            choice = {**choice, "rule": rec["rule"], "reason": rec["reason"], "suggested": None}
    elif rec["template"]:
        choice = {**rec, "suggested": None}
    else:
        raise ValidationAppError(rec["reason"], code="template_choice_needed", details={"options": rec["options"]})
    existing = db.scalars(select(DemoSite).where(DemoSite.business_id == business.id)
                          .order_by(DemoSite.updated_at.desc(), DemoSite.id.desc())).all()
    if existing and not confirm_new:
        raise ConflictError(f"У ліда вже є демо ({len(existing)}). Відкрийте наявне або підтвердьте створення нового — "
                            "наявні демо не змінюються.", code="demo_exists",
                            details={"demos": [{"id": d.id, "title": d.title} for d in existing[:5]],
                                     "total": len(existing), "template": choice["template"]})
    try:
        snapshot, spec = build(db, business, choice, now=now)
    except SpecError as exc:
        raise ValidationAppError(str(exc), code="invalid_spec", details=exc.errors[:20]) from exc
    return save_new(db, business, snapshot, spec, title), choice
