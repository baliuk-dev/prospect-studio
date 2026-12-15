"""Text helpers: whitespace cleanup, search normalisation, Ukrainian sorting, slugs.

Ukrainian letters are written as code points on purpose: Latin look-alikes
(a, e, o, p, c, x, i ...) would silently break matching.
"""
import re
import unicodedata
from typing import Any

_SPACES = re.compile(r"\s+")

_APOSTROPHES = str.maketrans(
    {
        "\u2019": "'",
        "\u02bc": "'",
        "\u2018": "'",
        "`": "'",
        "\u00b4": "'",
        "\u2032": "'",
        "\u02c8": "'",
    }
)

# Ukrainian alphabet in the correct order (33 letters).
_ALPHABET = (
    0x0430, 0x0431, 0x0432, 0x0433, 0x0491, 0x0434, 0x0435, 0x0454, 0x0436, 0x0437,
    0x0438, 0x0456, 0x0457, 0x0439, 0x043A, 0x043B, 0x043C, 0x043D, 0x043E, 0x043F,
    0x0440, 0x0441, 0x0442, 0x0443, 0x0444, 0x0445, 0x0446, 0x0447, 0x0448, 0x0449,
    0x044C, 0x044E, 0x044F,
)

_LATIN = (
    "a", "b", "v", "h", "g", "d", "e", "ye", "zh", "z",
    "i", "i", "yi", "y", "k", "l", "m", "n", "o", "p",
    "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch",
    "", "yu", "ya",
)

# Letter -> a character whose binary order equals the alphabet order.
_SORT_MAP = {chr(code): chr(0x0430 + index) for index, code in enumerate(_ALPHABET)}
_TRANSLIT = {chr(code): latin for code, latin in zip(_ALPHABET, _LATIN)}


def clean_text(value: Any) -> str:
    """Strip and collapse whitespace (NBSP included). None becomes an empty string."""
    if value is None:
        return ""
    return _SPACES.sub(" ", str(value)).strip()


def normalize_search(value: Any) -> str:
    """Lower-case text with unified apostrophes, for case-insensitive Cyrillic search.

    SQLite LOWER() does not handle Cyrillic, so this is done in Python.
    """
    text = unicodedata.normalize("NFKC", clean_text(value))
    return text.translate(_APOSTROPHES).lower()


def uk_sort_key(value: Any) -> str:
    """Key whose plain binary ordering follows the Ukrainian alphabet."""
    text = normalize_search(value).replace("'", "")
    return "".join(_SORT_MAP.get(char, char) for char in text)[:255]


def slugify(value: Any) -> str:
    """Latin slug from a Ukrainian title."""
    text = normalize_search(value).replace("'", "")
    latin = "".join(_TRANSLIT.get(char, char) for char in text)
    slug = re.sub(r"[^a-z0-9]+", "-", latin).strip("-")
    return slug[:60] or "category"


def transliterate(value: Any) -> str:
    """Lower-case Latin transliteration of Ukrainian text (other characters kept as is)."""
    text = normalize_search(value).replace("'", "")
    return "".join(_TRANSLIT.get(char, char) for char in text)

