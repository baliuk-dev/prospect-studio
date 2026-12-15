"""Fetch a business's own website and read the contacts it publishes. No database access.

Only the confirmed site is requested: its start page and up to max_pages-1 contact /
about pages linked from it on the same host. Every request goes through SafeFetcher
(SSRF checks, DNS pinning, timeouts, size limit, pacing) and robots.txt is respected.
Redirects off the site are not followed, so social networks, maps and directories
are never requested; links to profiles are only read from the site's HTML.
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional

from app.models.verification import EvidenceClassification
from app.services.contacts.base import FoundContact, unique
from app.services.contacts.web import contact_page_links, contacts_from_page, same_site
from app.services.verification import fetcher as F
from app.services.verification.classify import UrlClassifier, site_host
from app.services.verification.fetcher import FetchResult, SafeFetcher
from app.services.verification.page import parse_page
from app.services.verification.robots import RobotsPolicy
from app.services.verification.safety import UnsafeUrlError, parse_safe_url

logger = logging.getLogger(__name__)

MAX_PER_TYPE = 10


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class PageVisit:
    url: str
    final_url: Optional[str] = None
    status: Optional[int] = None
    contacts: int = 0
    error: Optional[str] = None


@dataclass
class SiteContacts:
    site_url: str
    contacts: list[FoundContact] = field(default_factory=list)
    pages: list[PageVisit] = field(default_factory=list)
    requests_made: int = 0
    skipped_over_limit: int = 0
    error: Optional[str] = None


class ContactCollector:
    def __init__(
        self,
        fetcher: SafeFetcher,
        *,
        classifier: Optional[UrlClassifier] = None,
        respect_robots: bool = True,
        user_agent: str = "PROSPECT-STUDIO",
        max_pages: int = 3,
        max_per_type: int = MAX_PER_TYPE,
        now: Callable[[], datetime] = _now,
    ) -> None:
        self.fetcher = fetcher
        self.classifier = classifier or UrlClassifier()
        self.respect_robots = respect_robots
        self.user_agent = user_agent
        self.max_pages = max(1, max_pages)
        self.max_per_type = max(1, max_per_type)
        self._now = now

    def close(self) -> None:
        self.fetcher.close()

    def _visit(self, url: str, host: str,
               robots: Optional[RobotsPolicy]) -> tuple[PageVisit, Optional[FetchResult]]:
        visit = PageVisit(url=url[:2000])
        if robots is not None:
            allowed, result = robots.check(url)
            if result is not None and result.error_kind and not result.responded:
                visit.error = result.error  # DNS / connection: the page would fail the same way
                return visit, None
            if not allowed:
                visit.error = "robots.txt забороняє завантаження сторінки"
                return visit, None
        result = self.fetcher.fetch(
            url,
            accept=lambda ctype: not ctype or ctype.startswith(F.HTML_TYPES),
            follow=lambda next_url: same_site(next_url, host),
        )
        visit.final_url = result.final_url
        visit.status = result.status
        if result.error_kind:
            visit.error = result.error
            return visit, None
        if not result.ok:
            visit.error = f"HTTP {result.status}"
            return visit, None
        if not result.body or not result.is_html:
            visit.error = "Сторінка не є HTML"
            return visit, None
        return visit, result

    def collect(self, site_url: str) -> SiteContacts:
        """Contacts from the site. Never raises for network problems."""
        outcome = SiteContacts(site_url=site_url)
        start = self.fetcher.requests_made
        try:
            parse_safe_url(site_url, self.fetcher.allowed_ports)
        except UnsafeUrlError as exc:
            outcome.error = str(exc)
            return outcome
        if self.classifier.classify(site_url) != EvidenceClassification.OWN_SITE:
            outcome.error = ("Адреса не є власним сайтом бізнесу: "
                             "соцмережі, карти й каталоги не завантажуються")
            return outcome
        host = site_host(site_url)
        robots = (RobotsPolicy(self.fetcher, self.user_agent,
                               follow=lambda next_url: same_site(next_url, host))
                  if self.respect_robots else None)

        found: list[FoundContact] = []
        queue = [site_url]
        index = 0
        while index < len(queue) and len(outcome.pages) < self.max_pages:
            url = queue[index]
            index += 1
            visit, result = self._visit(url, host, robots)
            outcome.pages.append(visit)
            if result is None:
                if index == 1:
                    outcome.error = visit.error
                continue
            page_url = result.final_url or url
            page = parse_page(result.body, result.charset)
            contacts = contacts_from_page(page, page_url, obtained_at=self._now())
            visit.contacts = len(contacts)
            found.extend(contacts)
            if index == 1:
                queue.extend(contact_page_links(page, page_url, self.max_pages - 1))

        per_type: dict[str, int] = {}
        for contact in unique(found):
            per_type[contact.type] = per_type.get(contact.type, 0) + 1
            if per_type[contact.type] > self.max_per_type:
                outcome.skipped_over_limit += 1
                continue
            outcome.contacts.append(contact)
        outcome.requests_made = self.fetcher.requests_made - start
        logger.info("Contacts from %s: %d found on %d page(s), %d request(s)", site_url,
                    len(outcome.contacts), len(outcome.pages), outcome.requests_made)
        return outcome
