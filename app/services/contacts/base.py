"""A contact found by a collector, before it is stored. No database access."""
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional


class ContactMethod:
    """Where on the source the value was read. Used for ordering and reports only."""

    TAG = "tag"                # OSM / source field (phone=..., contact:instagram=...)
    STRUCTURED = "structured"  # JSON-LD or schema.org microdata
    TEL = "tel"                # <a href="tel:...">
    MAILTO = "mailto"          # <a href="mailto:...">
    LINK = "link"              # <a href="https://instagram.com/...">
    TEXT = "text"              # visible page text

    # Explicit, machine-readable markup first; free text last.
    ORDER = (TAG, STRUCTURED, TEL, MAILTO, LINK, TEXT)


@dataclass(frozen=True)
class FoundContact:
    type: str
    raw: str
    normalized: str
    source: str
    source_url: Optional[str] = None
    obtained_at: Optional[datetime] = None
    method: str = ContactMethod.TEXT

    @property
    def identity(self) -> tuple[str, str]:
        return self.type, self.normalized


def unique(contacts: Iterable[FoundContact]) -> list[FoundContact]:
    """Drop repeats of (type, normalized value); the first occurrence wins."""
    seen: set[tuple[str, str]] = set()
    result = []
    for contact in contacts:
        if contact.identity in seen:
            continue
        seen.add(contact.identity)
        result.append(contact)
    return result
