"""E-mail normalisation and discovery in public page content.

Only addresses written openly (mailto: links, visible text, structured data) are
read. Obfuscated or protected addresses are not decoded.
"""
import re
from typing import Optional
from urllib.parse import unquote

_EMAIL = re.compile(r"^[^@\s;,]+@[^@\s;,]+\.[a-z]{2,}$", re.IGNORECASE)
_STRICT = re.compile(
    r"^[a-z0-9](?:[a-z0-9._%+\-]{0,62}[a-z0-9_\-])?@"
    r"(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$"
)
_IN_TEXT = re.compile(
    r"(?<![\w.%+\-])[A-Za-z0-9][A-Za-z0-9._%+\-]{0,63}@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}(?![\w\-])"
)

# Endings that are file names (logo@2x.png), not top-level domains.
FILE_ENDINGS = frozenset({
    "png", "jpg", "jpeg", "gif", "svg", "webp", "bmp", "ico", "avif", "tif", "tiff",
    "css", "js", "json", "xml", "map", "woff", "woff2", "ttf", "eot", "mp4", "webm",
})
# Example, template and technical domains (error trackers, site builders).
PLACEHOLDER_DOMAINS = frozenset({
    "example.com", "example.org", "example.net", "example.ua", "domain.com", "domain.ua",
    "email.com", "mail.example", "yourdomain.com", "yoursite.com", "site.com", "test.com",
    "sentry.io", "sentry-next.wixpress.com", "wixpress.com", "sentry.wixpress.com",
})
PLACEHOLDER_LOCALS = frozenset({
    "example", "your", "youremail", "your.email", "yourname", "name", "email", "user",
    "username", "test", "noreply", "no-reply", "no_reply", "donotreply", "do-not-reply",
    "mailer-daemon", "postmaster",
})


def normalize_email(value: str) -> Optional[str]:
    """Lower-case address or None. Accepts a leading "mailto:" (used by OSM tags too)."""
    text = value.strip().lower()
    if text.startswith("mailto:"):
        text = text[7:]
    return text if _EMAIL.match(text) else None


def is_public_email(email: Optional[str]) -> bool:
    """A real-looking contact address: strict syntax, no file names or placeholders."""
    if not email or len(email) > 254 or not _STRICT.match(email):
        return False
    local, _, domain = email.rpartition("@")
    if domain.rsplit(".", 1)[-1] in FILE_ENDINGS:
        return False
    if domain in PLACEHOLDER_DOMAINS or any(domain.endswith("." + d) for d in PLACEHOLDER_DOMAINS):
        return False
    return local not in PLACEHOLDER_LOCALS


def emails_from_mailto(value: str) -> list[tuple[str, str]]:
    """The part after "mailto:" -> [(raw, normalized)]. Query (?subject=...) is dropped."""
    address = unquote(value.split("?", 1)[0]).strip()
    result = []
    for part in address.split(","):
        part = part.strip()
        normalized = normalize_email(part) if part else None
        if normalized and is_public_email(normalized):
            result.append((part, normalized))
    return result


def find_emails_in_text(text: Optional[str], limit: int = 20) -> list[tuple[str, str]]:
    """(raw, normalized) addresses written in text, in order of appearance."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in _IN_TEXT.finditer(text or ""):
        raw = match.group(0)
        normalized = normalize_email(raw)
        if not normalized or normalized in seen or not is_public_email(normalized):
            continue
        seen.add(normalized)
        found.append((raw, normalized))
        if len(found) >= limit:
            break
    return found
