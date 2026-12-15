"""HTML -> the few things verification and contact collection need.

Title, description, visible text, phones, links (href + anchor text), mailto: and
tel: links, JSON-LD blocks and schema.org microdata (itemprop telephone / email).
Only the standard library parser is used. Scripts and styles are skipped, except
JSON-LD (structured data often holds the phone and address).
"""
import codecs
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Optional

from app.core.text import clean_text
from app.services.contacts.phones import normalize_phone

MAX_TEXT_CHARS = 300_000
MAX_LINKS = 1000
MAX_LINK_TEXT = 200
MAX_JSONLD_BLOCKS = 20
MAX_JSONLD_CHARS = 100_000
MAX_SPECIAL_LINKS = 50
MICRODATA_PROPS = ("telephone", "email")
_SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object"}
_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_\-]+)""", re.I)
_PHONE = re.compile(r"(?<![\d+])(\+?\(?\d[\d\s()\-.\u00a0]{7,20}\d)(?!\d)")


@dataclass
class PageInfo:
    title: str = ""
    description: str = ""
    site_name: str = ""
    text: str = ""
    structured: str = ""
    tel_links: list[str] = field(default_factory=list)
    phones: set[str] = field(default_factory=set)
    # Contact collection (stage 6, part 3).
    base_href: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)      # (href, anchor text)
    mailto_links: list[str] = field(default_factory=list)
    jsonld: list[str] = field(default_factory=list)                 # raw JSON-LD blocks
    microdata: list[tuple[str, str]] = field(default_factory=list)  # (itemprop, value)

    @property
    def all_text(self) -> str:
        return " ".join((self.title, self.site_name, self.description, self.text, self.structured))

    def snippet(self, limit: int = 500) -> Optional[str]:
        parts = [part for part in (self.title, self.description or self.site_name) if part]
        text = " — ".join(parts)
        return text[:limit] or None


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.info = PageInfo()
        self._skip_depth = 0
        self._in_title = False
        self._in_jsonld = False
        self._title: list[str] = []
        self._text: list[str] = []
        self._structured: list[str] = []
        self._jsonld_block: list[str] = []
        self._size = 0
        self._link: Optional[list] = None          # [href, [text parts]]
        self._itemprop: Optional[tuple[str, str, list[str]]] = None  # (prop, tag, parts)

    def handle_starttag(self, tag, attrs):
        attrs = {key.lower(): (value or "") for key, value in attrs}
        if tag == "script" and "ld+json" in attrs.get("type", "").lower():
            self._in_jsonld = True
            self._jsonld_block = []
            return
        itemprop = attrs.get("itemprop", "").strip().lower()
        if itemprop in MICRODATA_PROPS and len(self.info.microdata) < MAX_SPECIAL_LINKS:
            content = clean_text(attrs.get("content"))
            if content:
                self.info.microdata.append((itemprop, content[:500]))
            elif tag != "a":
                self._itemprop = (itemprop, tag, [])
        if tag == "base" and not self.info.base_href:
            self.info.base_href = attrs.get("href", "").strip()[:2000]
        if tag in _SKIP:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (attrs.get("name") or attrs.get("property") or "").lower()
            content = clean_text(attrs.get("content"))[:1000]
            if key in ("description", "og:description") and not self.info.description:
                self.info.description = content
            elif key == "og:site_name" and not self.info.site_name:
                self.info.site_name = content
            elif key == "og:title" and not self.info.site_name:
                self.info.site_name = content
        elif tag == "a":
            href = attrs.get("href", "").strip()
            lowered = href.lower()
            if lowered.startswith("tel:"):
                if len(self.info.tel_links) < MAX_SPECIAL_LINKS:
                    self.info.tel_links.append(href[4:])
            elif lowered.startswith("mailto:"):
                if len(self.info.mailto_links) < MAX_SPECIAL_LINKS:
                    self.info.mailto_links.append(href[7:])
            elif href and len(self.info.links) < MAX_LINKS:
                self._close_link()  # an unclosed <a> before this one
                self._link = [href[:2000], []]

    def _close_link(self) -> None:
        if self._link is not None:
            text = clean_text(" ".join(self._link[1]))[:MAX_LINK_TEXT]
            self.info.links.append((self._link[0], text))
            self._link = None

    def handle_endtag(self, tag):
        if self._itemprop is not None and tag == self._itemprop[1]:
            prop, _, parts = self._itemprop
            value = clean_text(" ".join(parts))
            if value:
                self.info.microdata.append((prop, value[:500]))
            self._itemprop = None
        if tag == "a":
            self._close_link()
        if tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            block = "".join(self._jsonld_block).strip()
            if block and len(self.info.jsonld) < MAX_JSONLD_BLOCKS:
                self.info.jsonld.append(block[:MAX_JSONLD_CHARS])
            self._jsonld_block = []
        elif tag in _SKIP and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_jsonld:
            self._structured.append(data)
            self._jsonld_block.append(data)
            return
        if self._skip_depth:
            return
        if self._link is not None and len(self._link[1]) < 20:
            self._link[1].append(data)
        if self._itemprop is not None and len(self._itemprop[2]) < 20:
            self._itemprop[2].append(data)
        if self._in_title:
            self._title.append(data)
            return
        if self._size < MAX_TEXT_CHARS:
            self._text.append(data)
            self._size += len(data)

    def result(self) -> PageInfo:
        self._close_link()
        self.info.title = clean_text(" ".join(self._title))[:500]
        self.info.text = clean_text(" ".join(self._text))[:MAX_TEXT_CHARS]
        self.info.structured = clean_text(" ".join(self._structured))[:50_000]
        return self.info


def _known(encoding: Optional[str]) -> Optional[str]:
    if not encoding:
        return None
    try:
        return codecs.lookup(encoding).name
    except LookupError:
        return None


def decode_body(body: bytes, charset: Optional[str] = None) -> str:
    """Header charset -> <meta charset> -> UTF-8 -> windows-1251 (common on old UA sites)."""
    candidates = [_known(charset)]
    match = _META_CHARSET.search(body[:4096])
    if match:
        candidates.append(_known(match.group(1).decode("ascii", "ignore")))
    for encoding in [c for c in candidates if c] + ["utf-8"]:
        try:
            return body.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return body.decode("cp1251", errors="replace")


def extract_phones(*texts: str) -> set[str]:
    found = set()
    for text in texts:
        for match in _PHONE.finditer(text or ""):
            normalized = normalize_phone(match.group(1))
            if normalized:
                found.add(normalized)
    return found


def parse_page(body: bytes, charset: Optional[str] = None) -> PageInfo:
    parser = _Parser()
    try:
        parser.feed(decode_body(body, charset))
        parser.close()
    except Exception:  # noqa: BLE001  broken HTML must never break a check
        pass
    info = parser.result()
    info.phones = extract_phones(info.text, info.structured, " ; ".join(info.tel_links))
    return info

