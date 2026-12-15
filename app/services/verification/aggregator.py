"""Probe results -> one status, confidence and reason. Pure functions, no I/O.

Rules (nothing is claimed without evidence):
- WEBSITE_FOUND: an own-site page answered 2xx and belongs to the business:
    source URL (OSM)  - name, phone or address on the page;
    search result     - phone or address, or name + city;
    guessed domain    - phone or address (a name alone is too weak).
- UNCERTAIN: a plausible site that could not be confirmed (no matches, bot
  protection 401/403/429, robots.txt, timeout), or no reliable search source.
- WEBSITE_BROKEN: the source URL is dead (domain does not exist, connection or
  TLS error, 404/410/5xx, redirect loop, private address) and nothing else was found.
- WEBSITE_NOT_FOUND: only when a search provider actually ran and found no own site.
"""
from dataclasses import dataclass, field
from typing import Optional

from app.models.verification import EvidenceClassification, WebsiteStatus
from app.services.verification import fetcher as F
from app.services.verification import resolver as R

SOURCE, SEARCH, GUESS = "source", "search", "guess"
BASE_SCORE = {SOURCE: 0.55, SEARCH: 0.4, GUESS: 0.3}
SIGNAL_SCORE = {"phone": 0.3, "address": 0.2, "name": 0.15, "city": 0.05}

BROKEN_ERRORS = {R.NOT_FOUND, F.CONNECT, F.TLS, F.TOO_MANY_REDIRECTS, F.BLOCKED, F.INVALID_URL,
                 F.PROTOCOL}
TRANSIENT_ERRORS = {R.TEMPORARY, R.TIMEOUT, F.TIMEOUT}
BOT_PROTECTION = {401, 403, 429}


@dataclass
class Probe:
    url: str
    origin: str                     # source | search | guess
    final_url: Optional[str] = None
    status: Optional[int] = None
    error_kind: Optional[str] = None
    classification: Optional[str] = None
    matches: dict = field(default_factory=dict)
    page_read: bool = False
    robots_blocked: bool = False

    @property
    def own(self) -> bool:
        return self.classification == EvidenceClassification.OWN_SITE

    @property
    def ok(self) -> bool:
        return self.error_kind is None and self.status is not None and 200 <= self.status < 300

    def score(self) -> float:
        value = BASE_SCORE[self.origin]
        for key, weight in SIGNAL_SCORE.items():
            if self.matches.get(key):
                value += weight
        return round(min(value, 0.98), 2)

    def confirmed(self) -> bool:
        if not (self.own and self.ok and self.page_read):
            return False
        m = self.matches
        strong = bool(m.get("phone") or m.get("address"))
        if self.origin == SOURCE:
            return strong or bool(m.get("name"))
        if self.origin == SEARCH:
            return strong or bool(m.get("name") and m.get("city"))
        return strong

    def plausible(self) -> bool:
        if not self.own:
            return False
        if self.origin == SOURCE:
            return (self.ok or self.robots_blocked or self.status in BOT_PROTECTION
                    or self.error_kind in TRANSIENT_ERRORS)
        return self.ok and self.page_read and bool(self.matches.get("name"))

    def broken(self) -> bool:
        if self.origin != SOURCE or self.robots_blocked:
            return False
        if self.error_kind in BROKEN_ERRORS:
            return True
        return self.error_kind is None and self.status is not None and (
            self.status in (404, 410) or self.status >= 500)


@dataclass
class Decision:
    status: str
    confidence: float
    reason: str
    selected_url: Optional[str] = None
    found_urls: list[str] = field(default_factory=list)


def _signals(probe: Probe) -> str:
    labels = {"name": "назва", "phone": "телефон", "address": "адреса", "city": "місто"}
    found = [label for key, label in labels.items() if probe.matches.get(key)]
    return ", ".join(found) if found else "збігів немає"


def decide(probes: list[Probe], *, search_ran: bool, search_note: Optional[str] = None,
           social_urls: Optional[list[str]] = None) -> Decision:
    confirmed = sorted((p for p in probes if p.confirmed()), key=lambda p: -p.score())
    plausible = [p for p in probes if not p.confirmed() and p.plausible()]
    broken = [p for p in probes if p.broken()]
    found_urls = list(dict.fromkeys(p.final_url or p.url for p in confirmed + plausible))

    if confirmed:
        best = confirmed[0]
        return Decision(
            WebsiteStatus.WEBSITE_FOUND, best.score(),
            f"Сайт відповідає бізнесу ({_signals(best)}): {best.final_url or best.url}",
            best.final_url or best.url, found_urls,
        )
    if plausible:
        best = max(plausible, key=lambda p: p.score())
        if best.robots_blocked:
            why = "robots.txt забороняє перевірку сторінки"
        elif best.status in BOT_PROTECTION:
            why = f"сайт відповідає {best.status} (захист від ботів)"
        elif best.error_kind in TRANSIENT_ERRORS:
            why = "сайт тимчасово не відповідає"
        else:
            why = f"на сторінці не підтверджено назву, телефон чи адресу ({_signals(best)})"
        return Decision(WebsiteStatus.UNCERTAIN, min(best.score(), 0.5),
                        f"Можливий сайт {best.final_url or best.url}: {why}", None, found_urls)
    if broken:
        probe = broken[0]
        detail = probe.error_kind or f"HTTP {probe.status}"
        confidence = 0.85 if probe.error_kind == R.NOT_FOUND or probe.status in (404, 410) else 0.7
        return Decision(WebsiteStatus.WEBSITE_BROKEN, confidence,
                        f"Сайт із джерела не працює ({detail}): {probe.url}")
    social = f"; знайдено лише профілі/каталоги: {len(social_urls)}" if social_urls else ""
    if search_ran:
        return Decision(WebsiteStatus.WEBSITE_NOT_FOUND, 0.7,
                        "Пошук і перевірені домени не дали власного сайту" + social)
    note = search_note or "пошуковий провайдер не налаштовано"
    return Decision(WebsiteStatus.UNCERTAIN, 0.2,
                    f"Власного сайту не знайдено, але надійного джерела для висновку немає "
                    f"({note})" + social)

