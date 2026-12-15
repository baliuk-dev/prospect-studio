"""KATOTTG object categories and hierarchy levels.

The category letters are Cyrillic. They are written as escapes on purpose:
Latin look-alikes would silently break matching.
"""
from typing import Optional

from app.core.text import clean_text

OBLAST = "\u041e"        # О - область, АР Крим
SPECIAL_CITY = "\u041a"  # К - місто зі спеціальним статусом
RAION = "\u0420"         # Р - район
HROMADA = "\u041d"       # Н - територіальна громада
CITY = "\u041c"          # М - місто
URBAN = "\u0422"         # Т - селище міського типу
VILLAGE = "\u0421"       # С - село
RURAL = "\u0425"         # Х - селище
DISTRICT = "\u0412"      # В - район у місті

PLACE_TYPES = {
    OBLAST: "Область",
    SPECIAL_CITY: "Місто зі спеціальним статусом",
    RAION: "Район",
    HROMADA: "Територіальна громада",
    CITY: "Місто",
    URBAN: "Селище міського типу",
    VILLAGE: "Село",
    RURAL: "Селище",
    DISTRICT: "Район у місті",
}

EXPECTED_LEVEL = {
    OBLAST: 1,
    SPECIAL_CITY: 1,
    RAION: 2,
    HROMADA: 3,
    CITY: 4,
    URBAN: 4,
    VILLAGE: 4,
    RURAL: 4,
    DISTRICT: 5,
}

LEVEL_LABELS = {
    1: "Області та міста зі спеціальним статусом",
    2: "Райони",
    3: "Територіальні громади",
    4: "Населені пункти",
    5: "Райони в містах",
}

# Some sources write the category with Latin letters.
_LATIN_TO_CYRILLIC = {
    "O": OBLAST,
    "K": SPECIAL_CITY,
    "P": RAION,
    "H": HROMADA,
    "M": CITY,
    "T": URBAN,
    "C": VILLAGE,
    "X": RURAL,
    "B": DISTRICT,
}


def normalize_place_type(value) -> Optional[str]:
    """One category letter (Cyrillic or Latin look-alike) -> Cyrillic letter, else None."""
    text = clean_text(value).upper()
    if len(text) != 1:
        return None
    text = _LATIN_TO_CYRILLIC.get(text, text)
    return text if text in PLACE_TYPES else None


def place_type_label(letter: Optional[str]) -> str:
    return PLACE_TYPES.get(letter, "—") if letter else "—"

