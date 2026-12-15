"""Fake DNS and HTTP for verification tests. Nothing here touches the network."""
from typing import Callable, Optional, Union

import httpx

from app.services.verification.fetcher import SafeFetcher
from app.services.verification.resolver import NOT_FOUND, DnsError

PUBLIC_IP = "93.184.216.34"


class FakeResolver:
    """host -> list of IPs, or an error kind string. Unknown hosts do not exist."""

    def __init__(self, records: Optional[dict[str, Union[list[str], str]]] = None) -> None:
        self.records = dict(records or {})
        self.calls: list[str] = []

    def add(self, host: str, ips: Union[list[str], str] = None) -> None:
        self.records[host] = ips if ips is not None else [PUBLIC_IP]

    def resolve(self, host: str) -> list[str]:
        self.calls.append(host)
        value = self.records.get(host)
        if value is None:
            raise DnsError(f"DNS: домен {host} не існує", NOT_FOUND)
        if isinstance(value, str):
            raise DnsError(f"DNS error for {host}", value)
        return list(value)


Route = Union[httpx.Response, Callable[[httpx.Request], httpx.Response]]


class FakeWeb:
    """Routes by (Host header, path). Missing robots.txt -> 404, other misses -> 404."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Route] = {}
        self.requests: list[httpx.Request] = []

    def page(self, host: str, path: str = "/", *, html: str = "", status: int = 200,
             headers: Optional[dict] = None, content: Optional[bytes] = None,
             content_type: str = "text/html; charset=utf-8") -> None:
        body = content if content is not None else html.encode("utf-8")
        hdrs = {"content-type": content_type, **(headers or {})}
        self.routes[(host, path)] = httpx.Response(status, headers=hdrs, content=body)

    def redirect(self, host: str, path: str, location: str, status: int = 301) -> None:
        self.routes[(host, path)] = httpx.Response(status, headers={"location": location})

    def route(self, host: str, path: str, handler: Route) -> None:
        self.routes[(host, path)] = handler

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = request.headers["host"]
        path = request.url.raw_path.decode().split("?")[0] or "/"
        route = self.routes.get((host, path))
        if route is None:
            return httpx.Response(404, headers={"content-type": "text/plain"}, content=b"nf")
        if callable(route) and not isinstance(route, httpx.Response):
            return route(request)
        return httpx.Response(route.status_code, headers=route.headers, content=route.content)

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def hosts_requested(self) -> list[str]:
        return [request.headers["host"] for request in self.requests]


def make_fetcher(web: FakeWeb, resolver: FakeResolver, **kwargs) -> SafeFetcher:
    params = dict(resolver=resolver, transport=web.transport, timeout_seconds=2,
                  max_redirects=3, max_bytes=64 * 1024, allowed_ports=(80, 443, 8080, 8443))
    params.update(kwargs)
    return SafeFetcher(**params)
