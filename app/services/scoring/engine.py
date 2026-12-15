"""The scoring calculation: pure, no database access.

score = round(100 * earned / total) - penalties, clamped to 0..100, where total is the
sum of the factor weights and earned is the sum of weight * fraction over the factors
whose data is known. A factor without data is "Невідомо": it gives no points and lowers
the completeness (the share of the total weight that is known), it is never guessed.
DO_NOT_CONTACT and CLIENT leads are excluded from the ranking: score 0, tier EXCLUDED,
the factors are still explained.
"""
from dataclasses import dataclass, field
from typing import Optional

from app.models.business import ContactType
from app.models.crm import CrmStatus, InteractionKind
from app.models.scoring import ScoreTier
from app.models.verification import WebsiteStatus
from app.schemas.scoring import ScoringRules
from app.services.scoring.rules import (
    FACTOR_LABELS,
    NICHE_LABELS,
    PENALTY_LABELS,
    niche_value,
)

FACTORS = ("website", "reachability", "online", "active", "niche", "response")
PENALTIES = ("closed", "rejected")

SOCIAL = (ContactType.INSTAGRAM, ContactType.FACEBOOK, ContactType.TELEGRAM,
          ContactType.TIKTOK)
MESSENGERS = (ContactType.EMAIL, ContactType.TELEGRAM)
REPLY_KINDS = (InteractionKind.CLIENT_REPLY, InteractionKind.AGREEMENT,
               InteractionKind.MEETING, InteractionKind.NEGOTIATION_RESULT)
OUTREACH_KINDS = (InteractionKind.CALL, InteractionKind.MESSAGE)
REPLY_STATUSES = (CrmStatus.INTERESTED, CrmStatus.NEGOTIATION)
NICHE_FRACTIONS = {"HIGH": 1.0, "MEDIUM": 0.6, "LOW": 0.25}

# OpenStreetMap lifecycle prefixes: "disused:shop=bakery" = the bakery is closed.
LIFECYCLE_PREFIXES = ("disused:", "abandoned:", "was:", "demolished:", "removed:", "razed:",
                      "destroyed:")
FEATURE_KEYS = ("shop", "amenity", "craft", "office", "tourism", "leisure", "healthcare",
                "club", "beauty", "sport")
CLOSED_HOURS = ("closed", "off")


@dataclass
class LeadInputs:
    business_id: int
    crm_status: str
    website_status: Optional[str] = None
    website_url: Optional[str] = None
    category_id: Optional[int] = None
    category_name: Optional[str] = None
    contact_types: set = field(default_factory=set)
    verified_contact: bool = False
    interaction_kinds: set = field(default_factory=set)
    osm_tags: dict = field(default_factory=dict)


@dataclass
class ScoreResult:
    business_id: int
    score: int
    tier: str
    completeness: int
    factors: list
    penalties: list
    excluded_reason: Optional[str] = None

    def breakdown(self) -> dict:
        return {"factors": self.factors, "penalties": self.penalties,
                "excluded_reason": self.excluded_reason}


def _clip(text: str, size: int = 60) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= size else text[: size - 1] + "…"


def _website(i: LeadInputs):
    status = i.website_status
    if status == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE:
        return 1.0, "Підтверджено вручну: сайту немає", None
    if status == WebsiteStatus.WEBSITE_NOT_FOUND:
        return 0.9, "Перевірка не знайшла сайту", None
    if status == WebsiteStatus.WEBSITE_BROKEN:
        return 0.8, "Сайт є, але не працює", None
    if status == WebsiteStatus.UNCERTAIN:
        if i.website_url:
            return 0.2, ("Не підтверджено: джерело вказує сайт, перевірка не дала певної "
                         "відповіді"), "verify_website"
        return 0.4, "Не підтверджено: перевірка не дала певної відповіді", "verify_website"
    if status == WebsiteStatus.WEBSITE_FOUND:
        return 0.0, "Сайт уже є", None
    return None, "Сайт ще не перевірено", "verify_website"


def _reachability(i: LeadInputs):
    types = i.contact_types
    if ContactType.PHONE in types:
        return 1.0, "Є телефон", None
    found = [t for t in MESSENGERS if t in types]
    if found:
        names = {ContactType.EMAIL: "e-mail", ContactType.TELEGRAM: "Telegram"}
        return 0.6, "Є " + " і ".join(names[t] for t in found) + ", телефону немає", "add_contact"
    if types:
        return 0.4, "Лише соцмережі або інші контакти", "add_contact"
    return None, "Контактів ще немає", "add_contact"


def _online(i: LeadInputs):
    social = [t for t in SOCIAL if t in i.contact_types]
    if not social:
        return None, "Соцмереж не знайдено", None
    names = ", ".join(t.capitalize() if t != ContactType.TIKTOK else "TikTok" for t in social)
    if i.website_status == WebsiteStatus.WEBSITE_FOUND:
        return 0.0, f"Є соцмережі ({names}) і сайт", None
    return 1.0, f"Активні в соцмережах ({names}), сайту немає", None


def closed_signs(tags: dict) -> list[str]:
    signs = []
    for key, value in tags.items():
        key_text = str(key)
        for prefix in LIFECYCLE_PREFIXES:
            if key_text.startswith(prefix) and key_text[len(prefix):] in FEATURE_KEYS:
                signs.append(f"{key_text}={_clip(value, 30)}")
        if key_text in ("disused", "abandoned") and str(value).strip().lower() == "yes":
            signs.append(f"{key_text}=yes")
    hours = str(tags.get("opening_hours") or "").strip().lower()
    if hours in CLOSED_HOURS:
        signs.append(f"opening_hours={hours}")
    if str(tags.get("shop") or "").strip().lower() == "vacant":
        signs.append("shop=vacant")
    return signs


def _active(i: LeadInputs, closed: list):
    if closed:
        return 0.0, "OpenStreetMap: ознаки закриття (" + ", ".join(closed[:3]) + ")", None
    hours = str(i.osm_tags.get("opening_hours") or "").strip()
    if hours:
        return 1.0, f"Вказано графік роботи в OpenStreetMap: {_clip(hours)}", None
    if i.verified_contact:
        return 1.0, "Контакт перевірено вручну", None
    return None, "Немає підтверджень, що бізнес працює", None


def _niche(i: LeadInputs, rules: ScoringRules):
    if not i.category_id:
        return None, "Категорію не вказано", None
    value = niche_value(rules, i.category_id)
    name = i.category_name or f"Категорія #{i.category_id}"
    if value is None:
        return None, f"Цінність ніші «{name}» не задано", "set_niche"
    return NICHE_FRACTIONS[value], f"{NICHE_LABELS[value]} цінність ніші «{name}»", None


def _response(i: LeadInputs):
    kinds = i.interaction_kinds
    replied = [k for k in REPLY_KINDS if k in kinds]
    if replied:
        return 1.0, "Є " + ", ".join(InteractionKind.LABELS[k].lower() for k in replied), None
    if i.crm_status in REPLY_STATUSES:
        return 1.0, f"Статус «{CrmStatus.LABELS[i.crm_status]}»", None
    if any(k in kinds for k in OUTREACH_KINDS) or i.crm_status == CrmStatus.CONTACTED:
        return 0.0, "Контакт був, відповіді ще немає", "log_interaction"
    return None, "Ще не контактували", "log_interaction"


def evaluate(inputs: LeadInputs, rules: ScoringRules) -> ScoreResult:
    weights = rules.weights.model_dump()
    total = sum(weights.values()) or 1
    closed = closed_signs(inputs.osm_tags)
    results = {
        "website": _website(inputs),
        "reachability": _reachability(inputs),
        "online": _online(inputs),
        "active": _active(inputs, closed),
        "niche": _niche(inputs, rules),
        "response": _response(inputs),
    }
    factors, earned, known_weight = [], 0.0, 0
    for key in FACTORS:
        fraction, detail, hint = results[key]
        weight = weights[key]
        max_points = 100.0 * weight / total
        known = fraction is not None
        points = max_points * fraction if known else 0.0
        if known:
            earned += points
            known_weight += weight
        factors.append({
            "key": key, "label": FACTOR_LABELS[key], "kind": "factor", "weight": weight,
            "max_points": round(max_points, 1), "known": known,
            "fraction": fraction, "points": round(points, 1), "detail": detail, "hint": hint,
        })

    penalty_rules = rules.penalties.model_dump()
    penalties, taken = [], 0
    applied = {
        "closed": ("OpenStreetMap: " + ", ".join(closed[:3])) if closed else None,
        "rejected": ("CRM-статус «Відхилено»"
                     if inputs.crm_status == CrmStatus.REJECTED else None),
    }
    for key in PENALTIES:
        if applied[key] and penalty_rules[key]:
            taken += penalty_rules[key]
            penalties.append({
                "key": key, "label": PENALTY_LABELS[key], "kind": "penalty",
                "weight": penalty_rules[key], "max_points": float(penalty_rules[key]),
                "known": True, "fraction": 1.0, "points": -float(penalty_rules[key]),
                "detail": applied[key], "hint": None,
            })

    score = max(0, min(100, round(earned) - taken))
    completeness = round(100 * known_weight / total)
    excluded = None
    if inputs.crm_status == CrmStatus.DO_NOT_CONTACT:
        excluded = "Позначено «Не контактувати»: лід не оцінюється"
    elif inputs.crm_status == CrmStatus.CLIENT:
        excluded = "Уже клієнт: лід не оцінюється"
    if excluded:
        return ScoreResult(inputs.business_id, 0, ScoreTier.EXCLUDED, completeness,
                           factors, penalties, excluded)
    if score >= rules.thresholds.hot:
        tier = ScoreTier.HOT
    elif score >= rules.thresholds.warm:
        tier = ScoreTier.WARM
    else:
        tier = ScoreTier.COLD
    return ScoreResult(inputs.business_id, score, tier, completeness, factors, penalties)
