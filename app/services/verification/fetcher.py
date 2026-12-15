"""SSRF-safe HTTP GET with manual redirects, DNS pinning, timeouts and a size limit."""
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional
from urllib.parse import urljoin

import httpx

from app.services.verification.resolver import DnsError, Resolver
from app.services.verification.safety import SafeUrl, UnsafeUrlError, check_ips, parse_safe_url

logger = logging.getLogger(__name__)

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
HTML_TYPES = ("text/html", "application/xhtml+xml")

# Error kinds stored in FetchResult.error_kind.
INVALID_URL = "INVALID_URL"
BLOCKED = "BLOCKED"
TIMEOUT = "TIMEOUT"
CONNECT = "CONNECT"
TLS = "TLS"
TOO_MANY_REDIRECTS = "TOO_MANY_REDIRECTS"
PROTOCOL = "PROTOCOL"
# A redirect the caller did not allow (e.g. contact collection never leaves the site).
REDIRECT_REFUSED = "REDIRECT_REFUSED"


@dataclass
class FetchResult:
    url: str
    final_url: Optional[str] = None
    status: Optional[int] = None
    redirect_chain: list[dict] = field(default_factory=list)
    content_type: Optional[str] = None
    charset: Optional[str] = None
    body: bytes = b""
    truncated: bool = False
    error_kind: Optional[str] = None
    error: Optional[str] = None
    ip: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error_kind is None and self.status is not None and 200 <= self.status < 300

    @property
    def responded(self) -> bool:
        """The server answered with some HTTP status (the site exists)."""
        return self.status is not None

    @property
    def is_html(self) -> bool:
        ctype = (self.content_type or "").lower()
        return not ctype or ctype.startswith(HTML_TYPES)


def parse_content_type(value: str) -> tuple[Optional[str], Optional[str]]:
    parts = [part.strip() for part in (value or "").split(";")]
    ctype = parts[0].lower() or None
    charset = None
    for part in parts[1:]:
        key, _, val = part.partition("=")
        if key.strip().lower() == "charset" and val.strip():
            charset = val.strip().strip('"').lower()
    return ctype, charset


class _Pacer:
    """Minimal interval between requests, shared by all fetchers in the process."""

    _lock = threading.Lock()
    _last = 0.0

    @classmethod
    def wait(cls, interval: float, sleep: Callable[[float], None]) -> None:
        if interval <= 0:
            return
        with cls._lock:
            delay = cls._last + interval - time.monotonic()
            if delay > 0:
                sleep(delay)
            cls._last = time.monotonic()


class SafeFetcher:
    def __init__(
        self,
        *,
        resolver: Resolver,
        transport: Optional[httpx.BaseTransport] = None,
        timeout_seconds: float = 10.0,
        max_redirects: int = 5,
        max_bytes: int = 1024 * 1024,
        user_agent: str = "PROSPECT-STUDIO",
        allowed_ports: Iterable[int] = (80, 443),
        min_interval_seconds: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.resolver = resolver
        self.max_redirects = max_redirects
        self.max_bytes = max_bytes
        self.allowed_ports = frozenset(allowed_ports)
        self.min_interval_seconds = min_interval_seconds
        self._sleep = sleep
        self.requests_made = 0
        self._client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            trust_env=False,  # never route data-derived URLs through env proxies
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.5,*/*;q=0.1",
                "Accept-Language": "uk,en;q=0.7",
            },
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "SafeFetcher":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _pin(self, target: SafeUrl) -> str:
        if target.ip_literal:
            return target.host
        return check_ips(self.resolver.resolve(target.host))[0]

    def _send(self, target: SafeUrl, ip: str, max_bytes: int, read_body) -> tuple:
        host = f"[{ip}]" if ":" in ip else ip
        pinned = f"{target.scheme}://{host}:{target.port}{target.path}"
        extensions = {"sni_hostname": target.host} if target.scheme == "https" else {}
        _Pacer.wait(self.min_interval_seconds, self._sleep)
        self.requests_made += 1
        request = self._client.build_request(
            "GET", pinned, headers={"Host": target.host_header}, extensions=extensions
        )
        response = self._client.send(request, stream=True)
        try:
            body, truncated = b"", False
            if read_body(response):
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= max_bytes:
                        truncated = True
                        break
                body = b"".join(chunks)[:max_bytes]
            return response.status_code, dict(response.headers), body, truncated
        finally:
            response.close()

    def fetch(self, url: str, *, max_bytes: Optional[int] = None,
              accept: Callable[[str], bool] = lambda ctype: True,
              follow: Optional[Callable[[str], bool]] = None) -> FetchResult:
        """GET url. Never raises for network problems: they are returned in the result.

        follow(next_url) can refuse a redirect before it is requested: the result then
        carries the redirect status and error_kind REDIRECT_REFUSED.
        """
        limit = max_bytes or self.max_bytes
        result = FetchResult(url=url)
        current = url
        seen: set[str] = set()

        def read_body(response: httpx.Response) -> bool:
            ctype = response.headers.get("content-type", "").split(";")[0].strip().lower()
            return 200 <= response.status_code < 300 and accept(ctype)

        for hop in range(self.max_redirects + 1):
            try:
                target = parse_safe_url(current, self.allowed_ports)
                result.final_url = target.url
                if target.url in seen:
                    result.error_kind, result.error = TOO_MANY_REDIRECTS, "Циклічний редирект"
                    return result
                seen.add(target.url)
                ip = self._pin(target)
                result.ip = ip
                status, headers, body, truncated = self._send(target, ip, limit, read_body)
            except UnsafeUrlError as exc:
                result.error_kind, result.error = exc.kind, str(exc)
                return result
            except DnsError as exc:
                result.error_kind, result.error = exc.kind, str(exc)
                return result
            except httpx.TimeoutException:
                result.error_kind, result.error = TIMEOUT, "Тайм-аут з'єднання"
                return result
            except httpx.ConnectError as exc:
                text = str(exc)
                if "SSL" in text.upper() or "CERTIFICATE" in text.upper():
                    result.error_kind, result.error = TLS, f"Помилка TLS: {text[:200]}"
                else:
                    result.error_kind, result.error = CONNECT, f"Немає з'єднання: {text[:200]}"
                return result
            except httpx.HTTPError as exc:
                result.error_kind, result.error = PROTOCOL, f"Помилка HTTP: {str(exc)[:200]}"
                return result

            result.status = status
            result.redirect_chain.append({"url": target.url, "status": status})
            location = headers.get("location")
            if status in REDIRECT_STATUSES and location:
                current = urljoin(target.url, location.strip())
                if follow is not None and not follow(current):
                    result.error_kind = REDIRECT_REFUSED
                    result.error = f"Редирект не виконано: {current[:300]}"
                    return result
                continue
            ctype, charset = parse_content_type(headers.get("content-type", ""))
            result.content_type, result.charset = ctype, charset
            result.body, result.truncated = body, truncated
            return result

        result.error_kind = TOO_MANY_REDIRECTS
        result.error = f"Більше {self.max_redirects} редиректів"
        return result

