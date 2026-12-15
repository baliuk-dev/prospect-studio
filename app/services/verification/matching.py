"""Does a page belong to the business? Name, phone, address and city signals."""
import re
from dataclasses import dataclass, field
from typing import Optional

from rapidfuzz import fuzz

from app.core.text import normalize_search, transliterate
from app.services.deduplication.normalize import LEGAL_FORMS
from app.services.verification.page import PageInfo

_QUOTES = re.compile("[\"'\u00ab\u00bb\u201e\u201c\u201d\u2018\u2019\u02bc`]")
_PUNCT = re.compile(r"[^\w\s]+", re.UNICODE)
_SPACES = re.compile(r"\s+")
_NUMBER = re.compile(r"^\d+[a-zа-яіїєґ]?$")

STREET_WORDS = frozenset({
    "вулиця", "вул", "проспект", "просп", "пр", "бульвар", "бул", "б-р", "площа", "пл",
    "провулок", "пров", "шосе", "узвіз", "набережна", "майдан", "тупик", "проїзд", "алея",
    "street", "str", "st", "avenue", "ave", "буд", "будинок", "м", "місто", "смт", "с",
    "село", "область", "обл", "район", "р-н", "україна", "ukraine",
})


@dataclass(frozen=True)
class BusinessFacts:
    business_id: Optional[int]
    name: str
    city: Optional[str] = None
    region: Optional[str] = None
    address: Optional[str] = None
    phones: tuple[str, ...] = ()
    # (url, source, field): URLs published by sources, e.g. ("https://x.ua", "osm", "website")
    source_urls: tuple[tuple[str, str, str], ...] = field(default_factory=tuple)


def norm(text: Optional[str]) -> str:
    value = _QUOTES.sub("", normalize_search(text or ""))
    value = _PUNCT.sub(" ", value).replace("_", " ")
    return _SPACES.sub(" ", value).strip()


def name_words(name: str) -> list[str]:
    return [word for word in norm(name).split(" ") if word and word not in LEGAL_FORMS]


def _stem(word: str) -> str:
    """Ukrainian endings change with case ("Вінниця" / "Вінниці"): compare a prefix."""
    if len(word) <= 4 or word.isdigit():
        return word
    return word[: max(4, len(word) - 2)]


def _contains_phrase(haystack: str, phrase: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {haystack} "


def match_name(name: str, page: PageInfo, page_norm: str, page_latin: str) -> bool:
    words = name_words(name)
    phrase = " ".join(words)
    if len(phrase.replace(" ", "")) < 3:
        return False
    if _contains_phrase(page_norm, phrase):
        return True
    latin = " ".join(transliterate(word) for word in words)
    if latin != phrase and _contains_phrase(page_latin, latin):
        return True
    # Joined spelling in a logo or title: "КаваНаРозі", "kavanarozi".
    joined = latin.replace(" ", "")
    if len(words) > 1 and len(joined) >= 6 and joined in page_latin.replace(" ", ""):
        return True
    head = norm(" ".join((page.title, page.site_name)))
    return bool(head) and fuzz.partial_ratio(phrase, head) >= 90


def _street_and_house(address: str) -> tuple[list[str], list[str]]:
    words, numbers = [], []
    for word in norm(address).split(" "):
        if not word or word in STREET_WORDS:
            continue
        if _NUMBER.match(word):
            numbers.append(word)
        elif len(word) >= 3 and not word.isdigit():
            words.append(word)
    return words, numbers


def match_address(address: Optional[str], page_norm: str) -> Optional[bool]:
    """Street words and the house number must both be on the page. None = nothing to compare."""
    if not address:
        return None
    words, numbers = _street_and_house(address)
    if not words or not numbers:
        return None
    tokens = page_norm.split(" ")
    token_set = set(tokens)
    if not all(any(token.startswith(_stem(word)) for token in token_set) for word in words):
        return False
    return any(number in token_set for number in numbers)


def match_city(city: Optional[str], page_norm: str) -> Optional[bool]:
    words = [word for word in norm(city).split(" ") if len(word) >= 3]
    if not words:
        return None
    tokens = set(page_norm.split(" "))
    return all(any(token.startswith(_stem(word)) for token in tokens) for word in words)


def match_page(facts: BusinessFacts, page: PageInfo) -> dict:
    page_norm = norm(page.all_text)
    page_latin = transliterate(page_norm)
    phones = set(facts.phones)
    return {
        "name": match_name(facts.name, page, page_norm, page_latin),
        "phone": (bool(phones & page.phones) if phones else None),
        "address": match_address(facts.address, page_norm),
        "city": match_city(facts.city, page_norm),
    }

