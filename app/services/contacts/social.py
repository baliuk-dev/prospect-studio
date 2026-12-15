"""Social profile links: detection and normalisation to one canonical URL.

Only links are read. Social networks themselves are never requested: a profile URL
is taken as published by the business (OSM tag, link on its own website).

Instagram, Facebook, Telegram and TikTok have their own contact types. Other
business channels (YouTube, LinkedIn, X/Twitter, Threads, Viber, WhatsApp) are
stored as OTHER with their canonical URL; social_platform() tells them apart.
Share buttons, posts, videos, invite and short links are not profiles and are ignored.
"""
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, unquote, urlsplit

from app.models.business import ContactType
from app.services.contacts.phones import normalize_phone

_HANDLE = re.compile(r"^@?([A-Za-z0-9_.\-]{2,100})$")
_X_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_YT_CHANNEL = re.compile(r"^UC[A-Za-z0-9_\-]{10,40}$")


@dataclass(frozen=True)
class _Platform:
    hosts: tuple[str, ...]
    base: str
    # First path segments that are site features (share, post, settings), not profiles.
    reserved: frozenset = frozenset()
    # First path segments meaning "the profile is the next segment" (t.me/s/name).
    nested: frozenset = frozenset()
    # Hosts that only carry short or redirect links.
    blocked_hosts: tuple[str, ...] = ()


PLATFORMS = {
    ContactType.INSTAGRAM: _Platform(
        hosts=("instagram.com", "instagr.am"),
        base="https://www.instagram.com/{}",
        reserved=frozenset({
            "p", "reel", "reels", "tv", "stories", "explore", "accounts", "direct", "about",
            "legal", "developer", "web", "share", "s", "emails", "challenge", "privacy",
            "tags", "locations", "oauth", "ar",
        }),
        nested=frozenset({"_u"}),
        blocked_hosts=("l.instagram.com", "help.instagram.com", "about.instagram.com"),
    ),
    ContactType.FACEBOOK: _Platform(
        hosts=("facebook.com", "fb.com", "fb.me"),
        base="https://www.facebook.com/{}",
        reserved=frozenset({
            "sharer", "sharer.php", "share", "share.php", "dialog", "plugins", "tr", "login",
            "login.php", "help", "policies", "policy.php", "privacy", "legal", "terms",
            "watch", "photo", "photo.php", "photos", "video.php", "videos", "story.php",
            "permalink.php", "hashtag", "search", "home.php", "l.php", "events",
            "marketplace", "gaming", "business", "ads", "settings", "notes", "media",
            "messages", "reel", "reels", "stories", "fundraisers", "recover", "checkpoint",
        }),
        nested=frozenset({"pg"}),
        blocked_hosts=("l.facebook.com", "lm.facebook.com", "developers.facebook.com",
                       "business.facebook.com", "connect.facebook.net"),
    ),
    ContactType.TELEGRAM: _Platform(
        hosts=("t.me", "telegram.me", "telegram.dog"),
        base="https://t.me/{}",
        reserved=frozenset({
            "share", "joinchat", "addstickers", "addemoji", "addlist", "proxy", "socks", "iv",
            "c", "login", "setlanguage", "addtheme", "confirmphone", "invoice", "boost",
        }),
        nested=frozenset({"s"}),
    ),
    ContactType.TIKTOK: _Platform(
        hosts=("tiktok.com",),
        base="https://www.tiktok.com/@{}",
        reserved=frozenset({
            "tag", "discover", "music", "legal", "about", "foryou", "explore", "share",
            "embed", "live", "search", "login", "signup", "trending", "following", "friends",
            "upload", "video", "t", "business", "creators", "privacy", "feedback",
        }),
        blocked_hosts=("vm.tiktok.com", "vt.tiktok.com", "ads.tiktok.com"),
    ),
}

# Kept for backward compatibility (Stage 5 imports).
SOCIAL_HOSTS = {kind: platform.hosts for kind, platform in PLATFORMS.items()}
SOCIAL_BASE = {kind: platform.base for kind, platform in PLATFORMS.items()}


def _bare_host(host: str) -> str:
    host = host.lower().rstrip(".")
    for prefix in ("www.", "m.", "mobile.", "web."):
        host = host.removeprefix(prefix)
    return host


def _host_matches(host: str, hosts) -> bool:
    host = _bare_host(host)
    return any(host == item or host.endswith("." + item) for item in hosts)


def _split_url(value: str):
    text = value.strip()
    url = text if "://" in text else "https://" + text.lstrip("/")
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    return parts, host.lower()


def _profile_from_url(kind: str, value: str) -> Optional[str]:
    platform = PLATFORMS[kind]
    split = _split_url(value)
    if split is None:
        return None
    parts, host = split
    if not _host_matches(host, platform.hosts):
        return None
    if any(host == blocked or host.endswith("." + blocked) for blocked in platform.blocked_hosts):
        return None
    segments = [unquote(segment) for segment in parts.path.split("/") if segment]
    if not segments:
        return None
    if segments[0].lower() in platform.nested:
        segments = segments[1:]
        if not segments:
            return None
    first = segments[0]
    if kind == ContactType.FACEBOOK and first.lower() in ("profile.php", "pages", "groups",
                                                         "people"):
        if first.lower() == "profile.php":
            ids = parse_qs(parts.query).get("id")
            if not ids or not ids[0].isdigit():
                return None
            return f"https://www.facebook.com/profile.php?id={ids[0]}"
        if len(segments) < 2:
            return None
        path = "/".join(segments[:3]).lower()
        return f"https://www.facebook.com/{path}"
    if first.lower() in platform.reserved:
        return None
    handle = first.lstrip("@")
    if not _HANDLE.match(handle):
        return None
    return platform.base.format(handle.lower())


def normalize_social(kind: str, value: str, *, allow_handle: bool = True) -> Optional[str]:
    """URL or @handle -> canonical lower-case profile URL, or None.

    allow_handle=False accepts only profile URLs (used for website tags and page
    links, where "kava.ua" is a domain, not an Instagram handle).
    """
    text = (value or "").strip()
    if not text or kind not in PLATFORMS:
        return None
    looks_like_url = "/" in text or ("." in text and not _HANDLE.match(text))
    if looks_like_url or not allow_handle:
        return _profile_from_url(kind, text)
    match = _HANDLE.match(text)
    if not match or match.group(1).lower() in PLATFORMS[kind].reserved:
        return None
    return PLATFORMS[kind].base.format(match.group(1).lower())


# ---------- OTHER channels ----------

def _youtube(value: str) -> Optional[str]:
    split = _split_url(value)
    if split is None:
        return None
    parts, host = split
    if not _host_matches(host, ("youtube.com",)) or _bare_host(host) not in ("youtube.com",):
        return None
    segments = [unquote(s) for s in parts.path.split("/") if s]
    if not segments:
        return None
    first = segments[0]
    if first.startswith("@") and _HANDLE.match(first[1:]):
        return f"https://www.youtube.com/@{first[1:].lower()}"
    if first.lower() == "channel" and len(segments) > 1 and _YT_CHANNEL.match(segments[1]):
        return f"https://www.youtube.com/channel/{segments[1]}"  # channel ids are case-sensitive
    if first.lower() in ("c", "user") and len(segments) > 1 and _HANDLE.match(segments[1]):
        return f"https://www.youtube.com/{first.lower()}/{segments[1].lower()}"
    return None


def _linkedin(value: str) -> Optional[str]:
    split = _split_url(value)
    if split is None:
        return None
    parts, host = split
    if not _host_matches(host, ("linkedin.com",)):
        return None
    segments = [unquote(s) for s in parts.path.split("/") if s]
    if len(segments) < 2 or segments[0].lower() not in ("company", "in", "school", "showcase"):
        return None
    if not _HANDLE.match(segments[1]):
        return None
    return f"https://www.linkedin.com/{segments[0].lower()}/{segments[1].lower()}"


_X_RESERVED = frozenset({
    "intent", "share", "home", "hashtag", "search", "i", "explore", "settings", "login",
    "signup", "tos", "privacy", "messages", "notifications", "compose", "account", "help",
})


def _x(value: str) -> Optional[str]:
    split = _split_url(value)
    if split is None:
        return None
    parts, host = split
    if _bare_host(host) not in ("twitter.com", "x.com"):
        return None
    segments = [s for s in parts.path.split("/") if s]
    if not segments:
        return None
    handle = segments[0].lstrip("@")
    if handle.lower() in _X_RESERVED or not _X_HANDLE.match(handle):
        return None
    return f"https://x.com/{handle.lower()}"


def _threads(value: str) -> Optional[str]:
    split = _split_url(value)
    if split is None:
        return None
    parts, host = split
    if _bare_host(host) not in ("threads.net", "threads.com"):
        return None
    segments = [s for s in parts.path.split("/") if s]
    if not segments or not segments[0].startswith("@") or not _HANDLE.match(segments[0][1:]):
        return None
    return f"https://www.threads.net/@{segments[0][1:].lower()}"


def _phone_digits(value: str) -> Optional[str]:
    text = unquote(value or "").strip()
    if text and text[0].isdigit() and not text.startswith("0"):
        text = "+" + text  # wa.me/380671234567: international digits without "+"
    phone = normalize_phone(text)
    return phone[1:] if phone else None


def _whatsapp(value: str) -> Optional[str]:
    split = _split_url(value)
    if split is None:
        return None
    parts, host = split
    bare = _bare_host(host)
    if bare == "wa.me":
        segments = [s for s in parts.path.split("/") if s]
        digits = _phone_digits(segments[0]) if segments else None
    elif bare in ("api.whatsapp.com", "whatsapp.com") and parts.path.rstrip("/") == "/send":
        phones = parse_qs(parts.query).get("phone")
        digits = _phone_digits(phones[0]) if phones else None
    else:
        return None
    return f"https://wa.me/{digits}" if digits else None


def _viber(value: str) -> Optional[str]:
    text = (value or "").strip()
    if not text.lower().startswith("viber://"):
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    action = (parts.netloc or parts.path.strip("/")).lower()
    query = parse_qs(parts.query)
    if action in ("chat", "add", "contact") and query.get("number"):
        phone = normalize_phone(query["number"][0].replace(" ", "+", 1)
                                if query["number"][0].startswith(" ") else query["number"][0])
        return f"viber://chat?number=%2B{phone[1:]}" if phone else None
    if action == "pa" and query.get("chatURI"):
        uri = query["chatURI"][0].strip()
        return f"viber://pa?chatURI={uri.lower()}" if _HANDLE.match(uri) else None
    return None


OTHER_NORMALIZERS = (
    ("youtube", _youtube), ("linkedin", _linkedin), ("x", _x), ("threads", _threads),
    ("whatsapp", _whatsapp), ("viber", _viber),
)


def normalize_other(value: str) -> Optional[str]:
    """Canonical URL of a YouTube / LinkedIn / X / Threads / WhatsApp / Viber profile."""
    for _, normalizer in OTHER_NORMALIZERS:
        normalized = normalizer(value)
        if normalized:
            return normalized
    return None


def social_from_url(url: str) -> Optional[tuple[str, str]]:
    """A link -> (contact type, canonical profile URL), or None if it is not a profile."""
    if not url:
        return None
    for kind in PLATFORMS:
        normalized = normalize_social(kind, url, allow_handle=False)
        if normalized:
            return kind, normalized
    normalized = normalize_other(url)
    return (ContactType.OTHER, normalized) if normalized else None


def social_platform(normalized: str) -> Optional[str]:
    """instagram / facebook / telegram / tiktok / youtube / linkedin / x / threads /
    whatsapp / viber for a canonical URL, None for anything else."""
    text = (normalized or "").lower()
    if text.startswith("viber://"):
        return "viber"
    for kind in PLATFORMS:
        if normalize_social(kind, text, allow_handle=False) == text:
            return kind.lower()
    for name, normalizer in OTHER_NORMALIZERS:
        if normalizer(normalized):
            return name
    return None
