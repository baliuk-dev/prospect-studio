"""Local-only request guard (stage 11.7 security audit).

PROSPECT STUDIO has no login: it is protected by listening on 127.0.0.1. Two browser
attacks still reach such a server from a web page the user happens to open:

* **CSRF** — a foreign page submits a form or a "simple" fetch to
  ``http://127.0.0.1:8000/api/...``. Browsers mark such requests with ``Origin`` /
  ``Sec-Fetch-Site``; changing requests (POST, PUT, PATCH, DELETE) from another origin
  are refused with 403 ``cross_origin``.
* **DNS rebinding** — a foreign domain is re-pointed to 127.0.0.1, so the browser treats
  the app as that domain. Such requests carry the foreign name in ``Host``; only local
  names, IP addresses, the host of ``PUBLIC_BASE_URL`` / ``HOST`` and ``ALLOWED_HOSTS``
  are accepted, the rest get 400 ``host_not_allowed``.

Requests without these headers (scripts, curl, tests) are not affected. The separate
public demo server (``app/public_server``) has its own guard.
"""
from __future__ import annotations

import ipaddress
from typing import Iterable, Optional
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.errors import error_body

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
LOCAL_NAMES = frozenset({"localhost", "testserver"})
DEFAULT_PORTS = {"http": 80, "https": 443}


def _hostname(value: str) -> str:
    """Host header / netloc → lower-case name without port and IPv6 brackets."""
    value = value.strip().lower()
    if value.startswith("["):
        return value[1:value.find("]")] if "]" in value else value[1:]
    if value.count(":") == 1:
        value = value.split(":", 1)[0]
    return value.rstrip(".")


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def allowed_hosts(settings: Settings) -> frozenset[str]:
    names: set[str] = set()
    for url in (settings.public_base_url,):
        if url:
            host = urlsplit(url).hostname
            if host:
                names.add(host.lower())
    if settings.host and not _is_ip(settings.host):
        names.add(settings.host.lower())
    for item in (settings.allowed_hosts or "").split(","):
        item = item.strip().lower()
        if item:
            names.add(item if item == "*" else _hostname(item))
    return frozenset(names)


def host_allowed(host_header: Optional[str], extra: Iterable[str]) -> bool:
    if not host_header:
        return True  # HTTP/1.0 clients; browsers always send Host
    extra = frozenset(extra)
    if "*" in extra:
        return True
    name = _hostname(host_header)
    if name in LOCAL_NAMES or name.endswith(".localhost") or _is_ip(name):
        return True
    return name in extra


def _netloc(scheme: str, netloc: str) -> str:
    netloc = netloc.strip().lower()
    port = DEFAULT_PORTS.get(scheme)
    if port and netloc.endswith(f":{port}") and not netloc.endswith("]"):
        netloc = netloc[: -len(f":{port}")]
    return netloc


def same_origin(origin: str, host_header: Optional[str], forwarded_host: Optional[str],
                trusted: frozenset[str] = frozenset()) -> bool:
    parts = urlsplit(origin.strip())
    if parts.scheme not in DEFAULT_PORTS or not parts.netloc:
        return False  # "null" (sandboxed frames, file://) or anything odd
    source = _netloc(parts.scheme, parts.netloc)
    if trusted and _hostname(parts.netloc) in trusted - {"*"}:
        return True  # the app's own configured name (PUBLIC_BASE_URL, ALLOWED_HOSTS)
    for candidate in (host_header, forwarded_host):
        if candidate:
            first = candidate.split(",", 1)[0]
            if source in (_netloc(parts.scheme, first), _netloc("http", first)):
                return True
    return False


def check(method: str, headers, extra: Iterable[str]) -> Optional[JSONResponse]:
    """None when the request may pass, otherwise the refusal response."""
    extra = frozenset(extra)
    host = headers.get("host")
    if not host_allowed(host, extra):
        return JSONResponse(status_code=400, content=error_body(
            "host_not_allowed",
            "Адреса застосунку не дозволена. PROSPECT STUDIO відкривається за адресою "
            "http://127.0.0.1:<порт>; власне ім'я хоста додай у ALLOWED_HOSTS у .env."))
    if method.upper() not in UNSAFE_METHODS:
        return None
    origin = headers.get("origin")
    if origin is not None:
        if same_origin(origin, host, headers.get("x-forwarded-host"), extra):
            return None
    elif headers.get("sec-fetch-site", "").lower() not in ("cross-site", "same-site"):
        return None
    return JSONResponse(status_code=403, content=error_body(
        "cross_origin",
        "Запит з іншого сайту відхилено: змінювати дані можна лише зі сторінок "
        "PROSPECT STUDIO."))


def middleware_for(settings: Settings):
    extra = allowed_hosts(settings)

    async def request_guard(request: Request, call_next):
        refusal = check(request.method, request.headers, extra)
        if refusal is not None:
            return refusal
        return await call_next(request)

    return request_guard
