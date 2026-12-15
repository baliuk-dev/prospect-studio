"""Candidate websites: source fields and domains made from the business name.

Guessed domains are only hypotheses. A guess counts as the business's website
only if the page also shows the business phone or address (see aggregator).
"""
import re
from typing import Iterable, Optional

from app.core.text import transliterate
from app.services.contacts.extract import WEBSITE_KEYS
from app.services.verification.matching import name_words

# Words that alone say nothing about a particular business.
GENERIC_WORDS = frozenset({
    "кафе", "кав'ярня", "кавярня", "кава", "ресторан", "бар", "піцерія", "магазин", "аптека",
    "перукарня", "барбершоп", "салон", "краси", "студія", "сто", "автосервіс", "шиномонтаж",
    "готель", "хостел", "пекарня", "кондитерська", "квіти", "продукти", "маркет", "фітнес",
    "стоматологія", "клініка", "центр", "ветклініка", "cafe", "coffee", "bar", "shop",
    "studio", "salon", "market", "hotel", "barbershop", "beauty", "pizza", "the",
})
_LATIN_WORD = re.compile(r"[^a-z0-9]+")


def source_urls_from_tags(tags: dict) -> list[tuple[str, str]]:
    """(url, tag) pairs from website, contact:website, url, contact:url (raw, unvalidated)."""
    found: list[tuple[str, str]] = []
    for key in WEBSITE_KEYS:
        value = (tags or {}).get(key)
        if not value:
            continue
        for part in str(value).split(";"):
            part = part.strip()
            if part:
                found.append((part[:1000], key))
    return found


def _latin_words(text: str) -> list[str]:
    result = []
    for word in name_words(text):
        latin = _LATIN_WORD.sub("", transliterate(word))
        if latin:
            result.append(latin)
    return result


def guess_domains(name: str, city: Optional[str], tlds: Iterable[str], limit: int) -> list[str]:
    """kava-na-rozi -> kavanarozi.com.ua, kavanarozi.ua, kava-na-rozi.com.ua, ... (deduplicated).

    Names made only of generic words ("Кафе", "Аптека") produce no guesses.
    """
    if limit <= 0:
        return []
    words = name_words(name)
    if not words or all(word in GENERIC_WORDS for word in words):
        return []
    latin = _latin_words(name)
    if len("".join(latin)) < 4:
        return []  # too short to be a distinctive domain, even with the city
    slugs = ["".join(latin), "-".join(latin)]
    city_latin = _latin_words(city or "")
    if city_latin:
        slugs.append("".join(latin) + "-" + "".join(city_latin))
    result: list[str] = []
    for slug in dict.fromkeys(slugs):
        if not 4 <= len(slug) <= 50:
            continue
        for tld in tlds:
            host = f"{slug}.{tld}"
            if host not in result:
                result.append(host)
    return result[:limit]

