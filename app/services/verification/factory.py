"""Build a VerificationEngine from settings. Tests pass a mock transport and resolver."""
from typing import Optional

import httpx

from app.core.config import Settings, get_settings
from app.services.verification.classify import UrlClassifier
from app.services.verification.fetcher import SafeFetcher
from app.services.verification.pipeline import VerificationEngine
from app.services.verification.resolver import Resolver, SystemResolver
from app.services.verification.search_providers.base import NullSearchProvider, SearchProvider


def build_search_provider(settings: Settings) -> SearchProvider:
    # Only "none" exists for now: see search_providers/base.py for the reasons.
    return NullSearchProvider()


def build_fetcher(
    settings: Optional[Settings] = None,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    resolver: Optional[Resolver] = None,
    sleep=None,
) -> SafeFetcher:
    """SSRF-safe fetcher with the VERIFICATION_* limits (also used for contact collection)."""
    settings = settings or get_settings()
    fetcher_kwargs = {}
    if sleep is not None:
        fetcher_kwargs["sleep"] = sleep
    return SafeFetcher(
        resolver=resolver or SystemResolver(settings.verification_dns_timeout_seconds),
        transport=transport,
        timeout_seconds=settings.verification_http_timeout_seconds,
        max_redirects=settings.verification_max_redirects,
        max_bytes=settings.verification_max_response_kb * 1024,
        user_agent=settings.verification_user_agent,
        allowed_ports=settings.verification_ports,
        min_interval_seconds=settings.verification_min_interval_seconds,
        **fetcher_kwargs,
    )


def build_classifier(settings: Optional[Settings] = None) -> UrlClassifier:
    settings = settings or get_settings()
    split = settings._split
    return UrlClassifier(
        extra_social=split(settings.verification_extra_social_domains),
        extra_directory=split(settings.verification_extra_directory_domains),
        extra_map=split(settings.verification_extra_map_domains),
    )


def build_engine(
    settings: Optional[Settings] = None,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    resolver: Optional[Resolver] = None,
    search: Optional[SearchProvider] = None,
    sleep=None,
) -> VerificationEngine:
    settings = settings or get_settings()
    fetcher = build_fetcher(settings, transport=transport, resolver=resolver, sleep=sleep)
    return VerificationEngine(
        fetcher,
        classifier=build_classifier(settings),
        search=search or build_search_provider(settings),
        respect_robots=settings.verification_respect_robots,
        user_agent=settings.verification_user_agent,
        max_probes=settings.verification_max_probes,
        domain_guessing=settings.verification_domain_guessing,
        guess_tlds=tuple(settings.verification_tlds),
        max_guesses=settings.verification_max_guesses,
    )
