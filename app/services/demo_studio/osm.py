"""Facts about a business taken from its OpenStreetMap tags (business_sources.raw).

Only what the tags say is used: opening hours, a description, cuisine and a few yes/no
amenities. Values that cannot be understood are kept as written (hours) or skipped.
"""
import re
from typing import Iterable, Optional

SOURCE = "OpenStreetMap"
DAYS = {"Mo": "Пн", "Tu": "Вт", "We": "Ср", "Th": "Чт", "Fr": "Пт", "Sa": "Сб", "Su": "Нд",
        "PH": "Свята"}
_DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su|PH)"
_RULE = re.compile(rf"^({_DAY}(?:\s*[-,]\s*{_DAY})*)\s+(.+)$")
_SPAN = r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}"
_TIMES = re.compile(rf"^{_SPAN}(?:\s*,\s*{_SPAN})*$")

# tag -> (accepted values, fact label, icon)
AMENITIES = (
    ("internet_access", {"wlan", "yes", "wifi"}, "Wi-Fi", "wifi"),
    ("outdoor_seating", {"yes"}, "Літній майданчик", "sun"),
    ("delivery", {"yes"}, "Доставка", "truck"),
    ("takeaway", {"yes", "only"}, "Можна взяти з собою", "bag"),
    ("reservation", {"yes", "recommended", "required"}, "Можна забронювати", "calendar"),
    ("wheelchair", {"yes"}, "Доступно для людей на кріслах колісних", "accessible"),
    ("air_conditioning", {"yes"}, "Кондиціонер", "snow"),
    ("smoking", {"no"}, "Без куріння", "smoke-free"),
    ("diet:vegetarian", {"yes", "only"}, "Є вегетаріанські страви", "leaf"),
    ("payment:cards", {"yes"}, "Оплата карткою", "card"),
    ("payment:contactless", {"yes"}, "Безконтактна оплата", "card"),
    ("parking", {"yes", "surface", "customers"}, "Паркування", "parking"),
)
CUISINE = {
    "coffee_shop": "кава", "italian": "італійська", "ukrainian": "українська",
    "pizza": "піца", "sushi": "суші", "japanese": "японська", "burger": "бургери",
    "georgian": "грузинська", "french": "французька", "asian": "азійська",
    "chinese": "китайська", "american": "американська", "regional": "регіональна",
    "international": "інтернаціональна", "mediterranean": "середземноморська",
    "seafood": "морепродукти", "steak_house": "стейки", "grill": "гриль",
    "barbecue": "барбекю", "vegetarian": "вегетаріанська", "vegan": "веганська",
    "dessert": "десерти", "cake": "торти", "ice_cream": "морозиво", "tea": "чай",
    "breakfast": "сніданки", "sandwich": "сендвічі", "kebab": "кебаб", "shawarma": "шаурма",
    "chicken": "курка", "fish": "риба", "crepe": "млинці", "pancake": "панкейки",
    "bubble_tea": "бабл-ті", "donut": "пончики", "bakery": "випічка", "noodle": "локшина",
    "thai": "тайська", "turkish": "турецька", "mexican": "мексиканська",
    "polish": "польська", "czech": "чеська", "german": "німецька", "european": "європейська",
    "hot_dog": "хот-доги", "wings": "крильця", "salad": "салати", "soup": "супи",
}


def _days(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    if text in ("Mo-Su", "Mo-Su,PH"):
        return "Щодня"
    out = []
    for part in text.split(","):
        if "-" in part:
            start, end = part.split("-", 1)
            out.append(f"{DAYS.get(start, start)}–{DAYS.get(end, end)}")
        else:
            out.append(DAYS.get(part, part))
    return ", ".join(out)


def _time(text: str) -> str:
    text = text.strip()
    low = text.lower()
    if low in ("off", "closed"):
        return "Вихідний"
    if low in ("24/7", "00:00-24:00", "00:00-23:59"):
        return "Цілодобово"
    if _TIMES.match(text):
        return ", ".join(part.strip().replace("-", "–") for part in text.split(","))
    return text


def parse_opening_hours(value: Optional[str]) -> list[dict]:
    """OSM opening_hours -> [{"days": "Пн–Пт", "time": "09:00–18:00"}, ...].

    A rule that is not understood keeps the whole value as one row (never guessed)."""
    text = (value or "").strip()
    if not text:
        return []
    if text in ("24/7",):
        return [{"days": "Щодня", "time": "Цілодобово"}]
    rows = []
    for rule in (r.strip() for r in text.split(";")):
        if not rule:
            continue
        match = _RULE.match(rule)
        if match:
            rows.append({"days": _days(match.group(1)), "time": _time(match.group(2))[:80]})
        elif _TIMES.match(rule):
            rows.append({"days": "Щодня", "time": _time(rule)})
        else:
            return [{"days": "", "time": text[:80]}]
    return rows[:10]


def _yes(tags: dict, key: str, values: set) -> bool:
    return str(tags.get(key, "")).strip().lower() in values


def facts_from_tags(tags: dict) -> list[dict]:
    facts = []
    cuisine = [c.strip() for c in str(tags.get("cuisine") or "").split(";") if c.strip()]
    labels = [CUISINE.get(c, c.replace("_", " ")) for c in cuisine if c != "coffee_shop"]
    if labels:
        facts.append({"key": "cuisine", "label": "Кухня: " + ", ".join(labels[:5]),
                      "source": SOURCE})
    for key, values, label, _icon in AMENITIES:
        if _yes(tags, key, values) and not any(f["label"] == label for f in facts):
            facts.append({"key": key, "label": label, "source": SOURCE})
    return facts[:12]


def fact_icon(key: str) -> str:
    for tag, _values, _label, icon in AMENITIES:
        if tag == key:
            return icon
    return "check"


def description(tags: dict) -> str:
    return str(tags.get("description:uk") or tags.get("description") or "").strip()[:600]


def merged_tags(raws: Iterable) -> dict:
    """Tags of all OSM sources of a business (the first value of a tag wins)."""
    tags: dict = {}
    for raw in raws:
        if isinstance(raw, dict) and isinstance(raw.get("tags"), dict):
            for key, value in raw["tags"].items():
                if isinstance(key, str) and isinstance(value, (str, int, float)):
                    tags.setdefault(key, str(value))
    return tags
