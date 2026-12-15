"""Verification pipeline for one business. No database access: facts in, outcome out.

Steps (ARCHITECTURE.md §5):
 1. SOURCE_FIELDS     URLs from website / contact:website / url / contact:url
 2. SEARCH_NAME_CITY  web search "name" + city (only with a configured provider)
 3. SEARCH_NAME_VARIANTS  domains made from the transliterated name
 4. DOMAIN_PROBE      DNS + HTTP (SSRF-safe), redirects, page match
 5. classification of every URL, then aggregation into a status
"""
import logging
from dataclasses import dataclass, field
from typing import Optional

from app.models.verification import CheckStep
from app.models.verification import EvidenceClassification as C
from app.services.verification import fetcher as F
from app.services.verification.aggregator import GUESS, SEARCH, SOURCE, Decision, Probe, decide
from app.services.verification.candidates import guess_domains
from app.services.verification.classify import UrlClassifier, site_host
from app.services.verification.fetcher import SafeFetcher
from app.services.verification.matching import BusinessFacts, match_page
from app.services.verification.page import parse_page
from app.services.verification.robots import RobotsPolicy
from app.services.verification.safety import UnsafeUrlError, parse_safe_url
from app.services.verification.search_providers.base import (
    NullSearchProvider,
    SearchError,
    SearchProvider,
)

logger = logging.getLogger(__name__)

MAX_SEARCH_HITS = 10


@dataclass
class EvidenceRecord:
    step: str
    source: Optional[str] = None
    query: Optional[str] = None
    url: Optional[str] = None
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    redirect_chain: Optional[list] = None
    classification: Optional[str] = None
    matches: Optional[dict] = None
    snippet: Optional[str] = None
    error: Optional[str] = None


@dataclass
class VerificationOutcome:
    status: str
    confidence: float
    reason: str
    selected_url: Optional[str]
    found_urls: list[str]
    checked_domains: list[str]
    evidence: list[EvidenceRecord] = field(default_factory=list)
    requests_made: int = 0


@dataclass
class _Candidate:
    url: str
    origin: str
    source: str
    query: Optional[str] = None


def _trim(text: Optional[str], limit: int) -> Optional[str]:
    return text[:limit] if text else text


class VerificationEngine:
    def __init__(
        self,
        fetcher: SafeFetcher,
        *,
        classifier: Optional[UrlClassifier] = None,
        search: Optional[SearchProvider] = None,
        respect_robots: bool = True,
        user_agent: str = "PROSPECT-STUDIO",
        max_probes: int = 8,
        domain_guessing: bool = True,
        guess_tlds: tuple[str, ...] = ("com.ua", "ua", "com"),
        max_guesses: int = 6,
    ) -> None:
        self.fetcher = fetcher
        self.classifier = classifier or UrlClassifier()
        self.search = search or NullSearchProvider()
        self.respect_robots = respect_robots
        self.user_agent = user_agent
        self.max_probes = max_probes
        self.domain_guessing = domain_guessing
        self.guess_tlds = tuple(guess_tlds)
        self.max_guesses = max_guesses

    def close(self) -> None:
        self.fetcher.close()

    # ---------- steps ----------

    def _source_candidates(self, facts: BusinessFacts, evidence: list[EvidenceRecord],
                           social: list[str]) -> list[_Candidate]:
        candidates = []
        for url, source, key in facts.source_urls:
            classification = self.classifier.classify(url)
            if classification != C.OWN_SITE:
                social.append(url)
                evidence.append(EvidenceRecord(
                    step=CheckStep.SOURCE_FIELDS, source=source, query=key, url=_trim(url, 2000),
                    classification=classification,
                    snippet="Посилання з джерела не є власним сайтом"))
                continue
            candidates.append(_Candidate(url, SOURCE, source, key))
        if not facts.source_urls:
            evidence.append(EvidenceRecord(
                step=CheckStep.SOURCE_FIELDS, source="osm",
                snippet="У полях website, contact:website, url, contact:url сайту немає"))
        return candidates

    def _search_candidates(self, facts: BusinessFacts, evidence: list[EvidenceRecord],
                           social: list[str]) -> tuple[list[_Candidate], bool, Optional[str]]:
        query = f"\"{facts.name}\" {facts.city}".strip() if facts.city else f"\"{facts.name}\""
        step = CheckStep.SEARCH_NAME_CITY if facts.city else CheckStep.SEARCH_NAME
        if not getattr(self.search, "available", False):
            note = "пошуковий провайдер не налаштовано"
            evidence.append(EvidenceRecord(step=step, source=self.search.name, query=query,
                                           error="Пошуковий провайдер не налаштовано"))
            return [], False, note
        try:
            hits = self.search.search(query, MAX_SEARCH_HITS)
        except SearchError as exc:
            evidence.append(EvidenceRecord(step=step, source=self.search.name, query=query,
                                           error=_trim(str(exc), 500)))
            return [], False, f"помилка пошуку: {exc}"
        candidates = []
        for hit in hits[:MAX_SEARCH_HITS]:
            classification = self.classifier.classify(hit.url)
            evidence.append(EvidenceRecord(
                step=step, source=self.search.name, query=query, url=_trim(hit.url, 2000),
                classification=classification, snippet=_trim(hit.title, 500)))
            if classification == C.OWN_SITE:
                candidates.append(_Candidate(hit.url, SEARCH, self.search.name, query))
            elif classification in (C.SOCIAL, C.DIRECTORY, C.MAP):
                social.append(hit.url)
        if not hits:
            evidence.append(EvidenceRecord(step=step, source=self.search.name, query=query,
                                           snippet="Пошук не дав результатів"))
        return candidates, True, None

    def _probe(self, candidate: _Candidate, facts: BusinessFacts,
               evidence: list[EvidenceRecord]) -> Probe:
        step = CheckStep.DOMAIN_PROBE
        probe = Probe(url=candidate.url, origin=candidate.origin)
        record = EvidenceRecord(step=step, source=candidate.source, query=candidate.query,
                                url=_trim(candidate.url, 2000))
        evidence.append(record)

        if self.respect_robots:
            allowed, robots = self.robots.check(candidate.url)
            if robots is not None and robots.error_kind and not robots.responded:
                # DNS / connection problem: the page request would fail the same way.
                probe.error_kind = robots.error_kind
                record.error = _trim(robots.error, 500)
                return probe
            if not allowed:
                probe.robots_blocked = True
                probe.classification = self.classifier.classify(candidate.url)
                record.classification = probe.classification
                record.http_status = robots.status if robots else None
                record.error = "robots.txt забороняє завантаження сторінки"
                return probe

        result = self.fetcher.fetch(candidate.url,
                                    accept=lambda ctype: not ctype or ctype.startswith(F.HTML_TYPES)
                                    or ctype == "text/plain")
        probe.final_url = result.final_url
        probe.status = result.status
        probe.error_kind = result.error_kind
        probe.classification = self.classifier.classify(result.final_url or candidate.url)
        record.final_url = _trim(result.final_url, 2000)
        record.http_status = result.status
        record.redirect_chain = result.redirect_chain or None
        record.classification = probe.classification
        record.error = _trim(result.error, 500)
        if result.ok and result.body and probe.own:
            page = parse_page(result.body, result.charset)
            probe.page_read = True
            probe.matches = match_page(facts, page)
            record.matches = probe.matches
            record.snippet = page.snippet()
            if result.truncated:
                record.error = "Сторінку обрізано за лімітом розміру"
        return probe

    # ---------- run ----------

    def run(self, facts: BusinessFacts) -> VerificationOutcome:
        self.robots = RobotsPolicy(self.fetcher, self.user_agent)
        start_requests = self.fetcher.requests_made
        evidence: list[EvidenceRecord] = []
        social: list[str] = []
        probes: list[Probe] = []
        checked: list[str] = []

        def probe_all(candidates: list[_Candidate]) -> None:
            for candidate in candidates:
                host = site_host(candidate.url)
                if host and host in checked:
                    continue
                if candidate.origin != GUESS:
                    if sum(1 for p in probes if p.origin != GUESS) >= self.max_probes:
                        evidence.append(EvidenceRecord(
                            step=CheckStep.DOMAIN_PROBE, source=candidate.source,
                            url=_trim(candidate.url, 2000),
                            error=f"Пропущено: ліміт {self.max_probes} перевірок на бізнес"))
                        continue
                try:
                    parse_safe_url(candidate.url, self.fetcher.allowed_ports)
                except UnsafeUrlError as exc:
                    evidence.append(EvidenceRecord(
                        step=CheckStep.DOMAIN_PROBE, source=candidate.source, query=candidate.query,
                        url=_trim(candidate.url, 2000), error=_trim(str(exc), 500)))
                    probes.append(Probe(url=candidate.url, origin=candidate.origin,
                                        error_kind=exc.kind, classification=C.OWN_SITE))
                    continue
                if host:
                    checked.append(host)
                probes.append(self._probe(candidate, facts, evidence))

        probe_all(self._source_candidates(facts, evidence, social))

        search_ran, search_note = False, None
        if not any(p.confirmed() for p in probes):
            found, search_ran, search_note = self._search_candidates(facts, evidence, social)
            probe_all(found)

        if self.domain_guessing and not any(p.confirmed() for p in probes):
            guesses = guess_domains(facts.name, facts.city, self.guess_tlds, self.max_guesses)
            evidence.append(EvidenceRecord(
                step=CheckStep.SEARCH_NAME_VARIANTS, source="guess", query=facts.name,
                snippet=(_trim("Варіанти домену: " + ", ".join(guesses), 500) if guesses
                         else "Назва надто загальна для варіантів домену")))
            probe_all([_Candidate(f"https://{host}/", GUESS, "guess", facts.name)
                       for host in guesses])

        decision: Decision = decide(probes, search_ran=search_ran, search_note=search_note,
                                    social_urls=list(dict.fromkeys(social)))
        return VerificationOutcome(
            status=decision.status,
            confidence=decision.confidence,
            reason=decision.reason,
            selected_url=decision.selected_url,
            found_urls=decision.found_urls,
            checked_domains=checked,
            evidence=evidence,
            requests_made=self.fetcher.requests_made - start_requests,
        )

