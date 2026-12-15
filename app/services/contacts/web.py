"""Contacts published on a business's own web page: PageInfo -> FoundContact.

Read, in this order (the first occurrence of a value wins):
 1. structured data: JSON-LD telephone / email / sameAs (contactPoint included)
    and schema.org microdata itemprop="telephone" / "email";
 2. tel: links;  3. mailto: links;  4. links to social profiles;
 5. phones and e-mails written in the visible text (stricter rules).
Nothing is requested here; the collector fetches pages.
"""
import json
from datetime import datetime
from typing import Iterator, Optional
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from app.core.text import normalize_search
from app.models.business import ContactSource, ContactType
from app.services.contacts.base import ContactMethod as M
from app.services.contacts.base import FoundContact, unique
from app.services.contacts.emails import emails_from_mailto, find_emails_in_text
from app.services.contacts.phones import (
    find_phones_in_text,
    is_plausible_phone,
    normalize_phone,
    split_phones,
)
from app.services.contacts.social import social_from_url
from app.services.verification.classify import site_host
from app.services.verification.page import PageInfo

MAX_TEXT_PHONES = 10
MAX_TEXT_EMAILS = 10
# JSON-LD branches that describe other people or companies (authors, reviewers).
SKIP_JSONLD_KEYS = frozenset({
    "author", "creator", "contributor", "editor", "review", "reviews", "funder", "sponsor",
    "accountableperson", "maintainer",
})
CONTACT_WORDS = ("contact", "kontakt", "контакт", "zvyaz", "zviaz", "zv-iazok", "зв'яз", "звяз")
ABOUT_WORDS = ("about", "pro-nas", "pro_nas", "pronas", "про нас", "o-nas", "о нас")
SKIP_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".zip", ".rar",
                   ".doc", ".docx", ".xls", ".xlsx", ".mp3", ".mp4", ".avi", ".exe")


def _as_strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _jsonld_nodes(node, depth: int = 0) -> Iterator[dict]:
    if depth > 10:
        return
    if isinstance(node, dict):
        yield node
        for key, value in node.items():
            if isinstance(key, str) and key.lower() in SKIP_JSONLD_KEYS:
                continue
            if isinstance(value, (dict, list)):
                yield from _jsonld_nodes(value, depth + 1)
    elif isinstance(node, list):
        for item in node[:200]:
            yield from _jsonld_nodes(item, depth + 1)


def structured_values(page: PageInfo) -> list[tuple[str, str]]:
    """("telephone" | "email" | "sameAs", value) from JSON-LD and microdata."""
    values: list[tuple[str, str]] = []
    for block in page.jsonld:
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            # Broken JSON-LD (trailing commas, comments): read numbers and addresses as text.
            values.extend(("telephone", raw) for raw, _ in find_phones_in_text(block, 10))
            values.extend(("email", raw) for raw, _ in find_emails_in_text(block, 10))
            continue
        for node in _jsonld_nodes(data):
            for key in ("telephone", "email", "sameAs"):
                values.extend((key, item.strip()) for item in _as_strings(node.get(key))
                              if item.strip())
    values.extend(page.microdata)
    return values


def _phones(value: str) -> list[tuple[str, str]]:
    text = unquote(value).strip()
    if text.lower().startswith("tel:"):
        text = text[4:]
    result = []
    for part in split_phones(text):
        phone = normalize_phone(part)
        if is_plausible_phone(phone):
            result.append((part, phone))
    return result


def contacts_from_page(page: PageInfo, page_url: str, *, obtained_at: Optional[datetime] = None,
                       source: str = ContactSource.WEBSITE) -> list[FoundContact]:
    base = urljoin(page_url, page.base_href) if page.base_href else page_url
    own_host = site_host(page_url)
    found: list[FoundContact] = []

    def add(kind: str, raw: str, normalized: str, method: str) -> None:
        if normalized and len(normalized) <= 500:
            found.append(FoundContact(kind, raw.strip()[:500] or normalized, normalized, source,
                                      page_url[:500], obtained_at, method))

    for key, value in structured_values(page):
        if key == "telephone":
            for raw, phone in _phones(value):
                add(ContactType.PHONE, raw, phone, M.STRUCTURED)
        elif key == "email":
            text = value[7:] if value.lower().startswith("mailto:") else value
            for raw, email in emails_from_mailto(text):
                add(ContactType.EMAIL, raw, email, M.STRUCTURED)
        elif key == "sameAs":
            social = social_from_url(value)
            if social:
                add(social[0], value, social[1], M.STRUCTURED)

    for href in page.tel_links:
        for raw, phone in _phones(href):
            add(ContactType.PHONE, raw, phone, M.TEL)

    for href in page.mailto_links:
        for raw, email in emails_from_mailto(href):
            add(ContactType.EMAIL, raw, email, M.MAILTO)

    for href, _ in page.links:
        try:
            url = urljoin(base, href)
        except ValueError:
            continue
        if own_host and site_host(url) == own_host:
            continue
        social = social_from_url(url)
        if social:
            add(social[0], href, social[1], M.LINK)

    for raw, phone in find_phones_in_text(page.text, MAX_TEXT_PHONES):
        add(ContactType.PHONE, raw, phone, M.TEXT)
    for raw, email in find_emails_in_text(page.text, MAX_TEXT_EMAILS):
        add(ContactType.EMAIL, raw, email, M.TEXT)

    return unique(found)


def _page_key(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(("", (parts.hostname or "").removeprefix("www."),
                       parts.path.rstrip("/") or "/", parts.query, "")).lower()


def same_site(url: str, host: Optional[str]) -> bool:
    """http(s) URL on exactly this site (www. ignored). Subdomains are other sites."""
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return False
    return bool(host) and scheme in ("http", "https") and site_host(url) == host


def contact_page_links(page: PageInfo, page_url: str, limit: int) -> list[str]:
    """Links to the contact / about pages of the same site, best first.

    Only links that are on the page are followed; no paths are guessed.
    """
    if limit <= 0:
        return []
    base = urljoin(page_url, page.base_href) if page.base_href else page_url
    host = site_host(page_url)
    seen = {_page_key(page_url)}
    scored: list[tuple[int, int, str]] = []
    for index, (href, text) in enumerate(page.links):
        if not href or href.startswith("#"):
            continue
        try:
            url = urljoin(base, href)
            parts = urlsplit(url)
        except ValueError:
            continue
        if not same_site(url, host) or parts.path.lower().endswith(SKIP_EXTENSIONS):
            continue
        url = urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))
        key = _page_key(url)
        if key in seen:
            continue
        haystack = normalize_search(f"{unquote(parts.path)} {text}")
        if any(word in haystack for word in CONTACT_WORDS):
            score = 2
        elif any(word in haystack for word in ABOUT_WORDS):
            score = 1
        else:
            continue
        seen.add(key)
        scored.append((-score, index, url[:2000]))
    scored.sort()
    return [url for _, _, url in scored[:limit]]
