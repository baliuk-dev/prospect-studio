"""Name normalisation for storage and fuzzy comparison."""
import re

from app.core.text import normalize_search, slugify

# Legal forms that say nothing about the business identity.
LEGAL_FORMS = frozenset({
    "тов", "фоп", "пп", "прат", "пат", "ат", "кп", "тзов", "дп", "спд", "сг",
    "llc", "ltd", "fop", "inc",
})

_QUOTES = re.compile("[\"'\u00ab\u00bb\u201e\u201c\u201d\u2018\u2019\u02bc`]")
_PUNCT = re.compile(r"[^\w\s]+", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize_name(name: str) -> str:
    """Lower case, no quotes, punctuation or legal forms. Stored in name_normalized."""
    text = _QUOTES.sub("", normalize_search(name))
    text = _PUNCT.sub(" ", text).replace("_", " ")
    words = [word for word in _SPACES.split(text) if word and word not in LEGAL_FORMS]
    return " ".join(words)[:255]


def name_key(name: str) -> str:
    """Latin key, so "Кава Хаус" and "Kava Khaus" compare as equal."""
    normalized = normalize_name(name)
    if not re.search(r"\w", normalized):
        return ""
    return slugify(normalized).replace("-", " ")

