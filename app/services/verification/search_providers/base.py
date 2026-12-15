"""SearchProvider interface.

A provider is used only if its terms allow this use, including keeping result
URLs as verification evidence. Research notes (stage 6):
- Brave Search API: terms forbid storing or caching search results (beyond
  transient use) without a dedicated agreement, so no adapter is shipped.
- Scraping search engine result pages is against their terms and is not done.
Without a provider the absence of a website is never claimed: the status stays
UNCERTAIN.
"""
from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class SearchHit:
    url: str
    title: Optional[str] = None
    snippet: Optional[str] = None


class SearchError(Exception):
    """The provider failed (quota, network, bad answer). The check becomes UNCERTAIN."""


class SearchProvider(Protocol):
    name: str
    available: bool

    def search(self, query: str, limit: int = 10) -> list[SearchHit]:
        """Return hits or raise SearchError."""


class NullSearchProvider:
    """No search provider configured."""

    name = "none"
    available = False

    def search(self, query: str, limit: int = 10) -> list[SearchHit]:
        raise SearchError("Пошуковий провайдер не налаштовано")

