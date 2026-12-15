"""Contacts and website from OpenStreetMap tags. Only what the source publishes."""
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from app.models.business import ContactType
from app.services.contacts.emails import normalize_email
from app.services.contacts.phones import normalize_phone, split_phones
from app.services.contacts.social import (  # noqa: F401  re-exported for Stage 5 imports
    SOCIAL_BASE,
    SOCIAL_HOSTS,
    _host_matches,
    _phone_digits,
    normalize_other,
    normalize_social,
    social_from_url,
)

PHONE_KEYS = ("phone", "contact:phone", "mobile", "contact:mobile", "phone:mobile")
EMAIL_KEYS = ("email", "contact:email")
WEBSITE_KEYS = ("website", "contact:website", "url", "contact:url")
SOCIAL_KEYS = {
    ContactType.INSTAGRAM: ("contact:instagram", "instagram"),
    ContactType.FACEBOOK: ("contact:facebook", "facebook"),
    ContactType.TELEGRAM: ("contact:telegram", "telegram"),
    ContactType.TIKTOK: ("contact:tiktok", "tiktok"),
}
# Other business channels, stored as OTHER with a canonical URL.
OTHER_URL_KEYS = ("contact:youtube", "youtube", "contact:linkedin", "linkedin",
                  "contact:twitter", "twitter", "contact:x", "contact:threads")
X_HANDLE_KEYS = ("contact:twitter", "twitter", "contact:x")
WHATSAPP_KEYS = ("contact:whatsapp", "whatsapp")
VIBER_KEYS = ("contact:viber", "viber")

_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]*:(?!\d)", re.IGNORECASE)
_X_HANDLE = re.compile(r"^@?([A-Za-z0-9_]{1,15})$")


@dataclass(frozen=True)
class ContactValue:
    type: str
    raw: str
    normalized: str


def _values(tags: dict, keys) -> list[str]:
    result = []
    for key in keys:
        value = tags.get(key)
        if value:
            result.extend(part.strip() for part in str(value).split(";") if part.strip())
    return result


def _other_from_tags(tags: dict) -> list[ContactValue]:
    found = []
    for key in OTHER_URL_KEYS:
        for raw in _values(tags, (key,)):
            normalized = normalize_other(raw)
            if not normalized and key in X_HANDLE_KEYS:
                match = _X_HANDLE.match(raw)
                normalized = f"https://x.com/{match.group(1).lower()}" if match else None
            if normalized:
                found.append(ContactValue(ContactType.OTHER, raw, normalized))
    for raw in _values(tags, WHATSAPP_KEYS):
        normalized = normalize_other(raw)
        if not normalized:
            digits = _phone_digits(raw)
            normalized = f"https://wa.me/{digits}" if digits else None
        if normalized:
            found.append(ContactValue(ContactType.OTHER, raw, normalized))
    for raw in _values(tags, VIBER_KEYS):
        normalized = normalize_other(raw)
        if not normalized:
            phone = normalize_phone(raw)
            normalized = f"viber://chat?number=%2B{phone[1:]}" if phone else None
        if normalized:
            found.append(ContactValue(ContactType.OTHER, raw, normalized))
    return found


def contacts_from_osm_tags(tags: dict) -> list[ContactValue]:
    found: dict[tuple[str, str], ContactValue] = {}
    tags = tags or {}

    for value in _values(tags, PHONE_KEYS):
        for raw in split_phones(value):
            normalized = normalize_phone(raw)
            if normalized:
                found.setdefault((ContactType.PHONE, normalized),
                                 ContactValue(ContactType.PHONE, raw, normalized))

    for raw in _values(tags, EMAIL_KEYS):
        normalized = normalize_email(raw)
        if normalized:
            found.setdefault((ContactType.EMAIL, normalized),
                             ContactValue(ContactType.EMAIL, raw, normalized))

    for kind, keys in SOCIAL_KEYS.items():
        for raw in _values(tags, keys):
            normalized = normalize_social(kind, raw)
            if normalized:
                found.setdefault((kind, normalized), ContactValue(kind, raw, normalized))

    for value in _other_from_tags(tags):
        found.setdefault((value.type, value.normalized), value)

    # A website tag that points to a social profile is a social contact, not a site.
    for raw in _values(tags, WEBSITE_KEYS):
        social = social_from_url(raw)
        if social:
            kind, normalized = social
            found.setdefault((kind, normalized), ContactValue(kind, raw, normalized))

    return list(found.values())


def website_from_osm_tags(tags: dict) -> Optional[str]:
    """First website-like tag that is an http(s) URL and not a social profile."""
    for raw in _values(tags, WEBSITE_KEYS):
        lowered = raw.lower()
        if _SCHEME.match(raw) and not lowered.startswith(("http://", "https://")):
            continue  # javascript:, mailto:, ftp: ... are not websites
        url = raw if lowered.startswith(("http://", "https://")) else "https://" + raw
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
            continue
        if any(_host_matches(parts.hostname, hosts) for hosts in SOCIAL_HOSTS.values()):
            continue
        return url[:1000]
    return None
