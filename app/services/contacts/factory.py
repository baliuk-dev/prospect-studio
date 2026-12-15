"""Build a ContactCollector from settings. Tests pass a mock transport and resolver."""
from typing import Optional

import httpx

from app.core.config import Settings, get_settings
from app.services.contacts.collector import ContactCollector
from app.services.verification.factory import build_classifier, build_fetcher
from app.services.verification.resolver import Resolver


def build_collector(
    settings: Optional[Settings] = None,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    resolver: Optional[Resolver] = None,
    sleep=None,
) -> ContactCollector:
    settings = settings or get_settings()
    return ContactCollector(
        build_fetcher(settings, transport=transport, resolver=resolver, sleep=sleep),
        classifier=build_classifier(settings),
        respect_robots=settings.verification_respect_robots,
        user_agent=settings.verification_user_agent,
        max_pages=settings.contacts_max_pages,
        max_per_type=settings.contacts_max_per_type,
    )
