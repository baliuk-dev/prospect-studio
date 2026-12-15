"""URL classification: own site, social profile, directory/marketplace, map, other.

Entries are "domain" (matches the domain and its subdomains), "domain/path"
(path prefix) or "label.*" (any TLD, e.g. "tripadvisor.*"). Extra domains come
from settings (VERIFICATION_EXTRA_*_DOMAINS).
"""
import re
from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import urlsplit

from app.models.verification import EvidenceClassification as C

SOCIAL_DOMAINS = (
    "instagram.com", "facebook.com", "fb.com", "fb.me", "m.me", "t.me", "telegram.me",
    "telegram.org", "tiktok.com", "youtube.com", "youtu.be", "twitter.com", "x.com",
    "linkedin.com", "threads.net", "pinterest.com", "vk.com", "ok.ru", "viber.com",
    "wa.me", "whatsapp.com", "linktr.ee", "taplink.cc", "taplink.ws", "snapchat.com",
)
MAP_DOMAINS = (
    "google.com/maps", "google.com.ua/maps", "maps.google.com", "maps.google.com.ua",
    "goo.gl/maps", "maps.app.goo.gl", "g.page", "openstreetmap.org", "osm.org",
    "2gis.ua", "2gis.com", "2gis.ru", "visicom.ua", "waze.com", "maps.apple.com",
    "bing.com/maps", "yandex.ua/maps", "yandex.ru/maps", "yandex.com/maps",
    "here.com", "mapy.cz",
)
DIRECTORY_DOMAINS = (
    "tripadvisor.*", "booking.com", "yelp.com", "foursquare.com", "restaurantguru.com",
    "prom.ua", "olx.ua", "rozetka.com.ua", "epicentrk.ua", "zakaz.ua", "glovoapp.com",
    "wolt.com", "bolt.eu", "booksy.com", "doc.ua", "helsi.me", "likar.info",
    "work.ua", "robota.ua", "rabota.ua", "youcontrol.com.ua", "opendatabot.ua",
    "clarity-project.info", "ua-region.com.ua", "all.biz", "kompass.com",
    "wikipedia.org", "wikidata.org", "firmy.net", "inforesist.org", "otzyvua.net",
    "google.com/search", "airbnb.com", "hotels.com", "expedia.com", "agoda.com",
)
# Not a business website, but not a profile/directory/map either.
OTHER_DOMAINS = (
    "bit.ly", "tinyurl.com", "docs.google.com", "drive.google.com", "forms.gle",
    "sites.google.com/view", "play.google.com", "apps.apple.com", "dropbox.com",
)


@dataclass(frozen=True)
class _Rule:
    domain: str
    path: str = ""
    any_tld: bool = False

    @classmethod
    def parse(cls, entry: str) -> Optional["_Rule"]:
        text = entry.strip().lower().removeprefix("https://").removeprefix("http://")
        if not text:
            return None
        domain, _, path = text.partition("/")
        domain = domain.removeprefix("www.")
        if domain.endswith(".*"):
            return cls(domain[:-2], f"/{path}" if path else "", True)
        return cls(domain, f"/{path}" if path else "")

    def matches(self, host: str, path: str) -> bool:
        if self.any_tld:
            if not re.search(rf"(^|\.){re.escape(self.domain)}\.[a-z]{{2,}}(\.[a-z]{{2,}})?$", host):
                return False
        elif not (host == self.domain or host.endswith("." + self.domain)):
            return False
        return not self.path or path.lower().startswith(self.path)


def _rules(entries: Iterable[str]) -> list[_Rule]:
    return [rule for rule in (_Rule.parse(entry) for entry in entries) if rule]


class UrlClassifier:
    def __init__(self, *, extra_social: Iterable[str] = (), extra_directory: Iterable[str] = (),
                 extra_map: Iterable[str] = ()) -> None:
        # Order matters: path-specific map rules before generic google.com rules.
        self._groups = [
            (C.MAP, _rules((*MAP_DOMAINS, *extra_map))),
            (C.SOCIAL, _rules((*SOCIAL_DOMAINS, *extra_social))),
            (C.DIRECTORY, _rules((*DIRECTORY_DOMAINS, *extra_directory))),
            (C.OTHER, _rules(OTHER_DOMAINS)),
        ]

    def classify(self, url: Optional[str]) -> str:
        if not url:
            return C.OTHER
        text = url.strip()
        if "://" not in text:
            text = "https://" + text
        try:
            parts = urlsplit(text)
        except ValueError:
            return C.OTHER
        host = (parts.hostname or "").lower().rstrip(".")
        if not host or "." not in host:
            return C.OTHER
        host = host.removeprefix("www.").removeprefix("m.")
        path = parts.path or "/"
        for classification, rules in self._groups:
            if any(rule.matches(host, path) for rule in rules):
                return classification
        if host.replace(".", "").isdigit() or ":" in host:
            return C.OTHER  # a bare IP address is not a business website
        return C.OWN_SITE


def site_host(url: Optional[str]) -> Optional[str]:
    """Host without www., used to deduplicate candidates and fill checked_domains."""
    if not url:
        return None
    text = url if "://" in url else "https://" + url
    try:
        host = urlsplit(text).hostname
    except ValueError:
        return None
    return host.lower().rstrip(".").removeprefix("www.") if host else None

