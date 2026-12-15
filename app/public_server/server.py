"""The public demo server: Starlette app serving published demos and one feedback form.

Routes (everything else is the same plain 404):
    GET  /healthz                 {"ok": true} — the main app checks whether it runs
    GET  /_ps/feedback.css        styles of the feedback block and the 404 page
    GET  /favicon.ico, /robots.txt  empty icon, "Disallow: /" (no 404 for browsers / robots)
    GET  /d/{token}               308 -> /d/{token}/
    GET  /d/{token}/              the published page (+ the feedback block)
    GET  /d/{token}/assets/...    only files listed in the site's manifest
    POST /d/{token}/feedback      the feedback form (urlencoded, at most 8 KB)

Every response carries strict security headers (CSP without inline code, no framing, no
referrer, noindex). Unknown tokens, files and paths answer an identical 404; a client
that collects many 404s is refused (429) for a while, so tokens cannot be guessed by
brute force (and a 256-bit token cannot be guessed anyway).
"""
import asyncio
import json
import logging
import re
import time
import unicodedata
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlsplit

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, Response
from starlette.routing import Route

from app.public_server import guard, pages
from app.public_server.config import PublicConfig
from app.public_server.config import load as load_config
from app.public_server.layout import (
    MAX_COMMENT,
    MAX_CONTACT,
    MAX_NAME,
    REACTIONS,
    read_manifest,
    site_dir,
)
from app.public_server.store import Store

logger = logging.getLogger("prospect.public")

MAX_BODY = 8 * 1024
FLUSH_SECONDS = 15.0
CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
       "font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
SECURITY_HEADERS = [
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"x-robots-tag", b"noindex, nofollow, noarchive"),
    (b"permissions-policy",
     b"camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
]
CONTENT_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".gif": "image/gif", ".webp": "image/webp",
                 # Demo Studio 2.0 (stage 3): library fonts, SVG images, 3D models, licence texts
                 ".woff2": "font/woff2", ".svg": "image/svg+xml", ".glb": "model/gltf-binary",
                 ".txt": "text/plain; charset=utf-8"}
# Link previews and robots are not views of a person.
BOTS = re.compile(r"bot|crawl|spider|preview|facebookexternalhit|whatsapp|viber|skype|slack|"
                  r"discord|curl|wget|python|httpx|go-http|java/|headless", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@dataclass
class Site:
    stamp: int
    manifest: dict
    html: str
    folder: Path


class Sites:
    """Manifests and pages read from disk, re-read when site.json changes."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._cache: dict[str, Site] = {}

    def get(self, token: str) -> Optional[Site]:
        folder = site_dir(self.root, token)
        if folder is None:
            return None
        try:
            if folder.is_symlink() or not folder.is_dir():
                self._cache.pop(token, None)
                return None
            stamp = (folder / "site.json").stat().st_mtime_ns
        except OSError:
            self._cache.pop(token, None)
            return None
        cached = self._cache.get(token)
        if cached is not None and cached.stamp == stamp:
            return cached
        manifest = read_manifest(folder)
        if manifest is None:
            return None
        try:
            html = (folder / "index.html").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        if len(self._cache) > 256:
            self._cache.clear()
        site = Site(stamp=stamp, manifest=manifest, html=html, folder=folder)
        self._cache[token] = site
        return site

    def file(self, site: Site, path: str) -> Optional[Path]:
        if path == "index.html" or path not in site.manifest["files"]:
            return None
        target = site.folder / path
        try:
            resolved = target.resolve(strict=True)
            if not resolved.is_relative_to(site.folder.resolve(strict=True)) \
                    or not resolved.is_file():
                return None
        except (OSError, RuntimeError):
            return None
        return resolved


def _clean(value: Optional[str], limit: int, *, lines: bool = False) -> Optional[str]:
    if value is None:
        return None
    text = unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")
    if not lines:
        text = text.replace("\n", " ")
    text = _CONTROL.sub("", text).strip()
    return text[:limit] or None


class Guard:
    """ASGI middleware: refuse penalised clients, add the headers, count 404s."""

    def __init__(self, app, penalty: guard.Penalty) -> None:
        self.app = app
        self.penalty = penalty

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers") or []}
        peer = (scope.get("client") or (None, None))[0]
        ip, _ = guard.client_ip(peer, headers)
        scope.setdefault("state", {})["ip"] = ip
        if self.penalty.blocked(ip):
            await _send_plain(send, 429, pages.LIMIT_HTML)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                if message["status"] == 404:
                    self.penalty.miss(ip)
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in SECURITY_HEADERS if k not in existing]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        await self.app(scope, receive, send_with_headers)


async def _send_plain(send, status: int, html: str) -> None:
    body = html.encode("utf-8")
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"text/html; charset=utf-8"),
        (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"), (b"retry-after", b"600"), *SECURITY_HEADERS]})
    await send({"type": "http.response.body", "body": body})


def not_found() -> HTMLResponse:
    return HTMLResponse(pages.NOT_FOUND_HTML, status_code=404,
                        headers={"Cache-Control": "no-store"})


def create_app(config: Optional[PublicConfig] = None) -> Guard:
    config = config or load_config()
    root = config.site_dir
    store = Store(root)
    sites = Sites(root)
    secret = guard.load_secret(root)
    posts = guard.Window(5, 600.0)         # feedback forms per address per 10 minutes
    viewers = guard.Window(1, 1800.0)      # one view per address and page per 30 minutes

    def ip_of(request: Request) -> str:
        return request.scope.get("state", {}).get("ip") or "unknown"

    async def health(request: Request) -> Response:
        return Response(json.dumps({"ok": True, "service": "prospect-public"}),
                        media_type="application/json", headers={"Cache-Control": "no-store"})

    async def css(request: Request) -> Response:
        return Response(pages.FEEDBACK_CSS, media_type="text/css; charset=utf-8",
                        headers={"Cache-Control": "public, max-age=3600"})

    async def favicon(request: Request) -> Response:
        return Response(status_code=204, headers={"Cache-Control": "public, max-age=86400"})

    async def robots(request: Request) -> Response:
        return Response("User-agent: *\nDisallow: /\n", media_type="text/plain; charset=utf-8",
                        headers={"Cache-Control": "public, max-age=86400"})

    async def slash(request: Request) -> Response:
        token = request.path_params["token"]
        if sites.get(token) is None:
            return not_found()
        return Response(status_code=308, headers={"Location": f"/d/{token}/",
                                                  "Cache-Control": "no-store"})

    async def index(request: Request) -> Response:
        token = request.path_params["token"]
        site = sites.get(token)
        if site is None:
            return not_found()
        status = request.query_params.get("fb")
        block = None
        if site.manifest["feedback"] and config.feedback_enabled:
            block = pages.feedback_block(guard.form_token(secret, token),
                                         status if status in pages.MESSAGES else None)
        if request.method == "GET" and status is None:
            peer = (request.client.host if request.client else None)
            ip, forwarded = guard.client_ip(peer, request.headers)
            local = guard._is_loopback(peer) and not forwarded
            agent = request.headers.get("user-agent") or ""
            if not local and not BOTS.search(agent) and viewers.hit(f"{ip}|{token}"):
                store.add_view(token)
        return HTMLResponse(pages.inject(site.html, block), headers={"Cache-Control": "no-store"})

    async def asset(request: Request) -> Response:
        site = sites.get(request.path_params["token"])
        if site is None:
            return not_found()
        path = request.path_params["path"]
        target = sites.file(site, path)
        media = CONTENT_TYPES.get(Path(path).suffix.lower())
        if target is None or media is None:
            return not_found()
        return FileResponse(target, media_type=media,
                            headers={"Cache-Control": "private, max-age=300"})

    def back(code: str) -> Response:
        return Response(status_code=303, headers={"Location": f"./?fb={code}#ps-feedback",
                                                  "Cache-Control": "no-store"})

    async def feedback(request: Request) -> Response:
        token = request.path_params["token"]
        site = sites.get(token)
        if site is None or not site.manifest["feedback"] or not config.feedback_enabled:
            return not_found()
        origin = request.headers.get("origin")
        host = request.headers.get("host") or ""
        if (origin and origin != "null" and urlsplit(origin).netloc.lower() != host.lower()) \
                or request.headers.get("sec-fetch-site") == "cross-site":
            return Response("Forbidden", status_code=403, media_type="text/plain")
        kind = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        if kind != "application/x-www-form-urlencoded":
            return Response("Unsupported Media Type", status_code=415, media_type="text/plain")
        declared = request.headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY):
            return Response("Payload Too Large", status_code=413, media_type="text/plain")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                return Response("Payload Too Large", status_code=413, media_type="text/plain")
        if not posts.hit(ip_of(request)):
            return back("limit")
        try:
            form = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=12)
        except (UnicodeDecodeError, ValueError):
            return back("invalid")

        def field(name: str) -> Optional[str]:
            values = form.get(name)
            return values[0] if values else None

        if (field("website") or "").strip():
            logger.info("Public feedback: honeypot filled, ignored")
            return back("ok")  # a bot: pretend it worked, store nothing
        nonce, reason = guard.check_form_token(secret, token, field("t") or "")
        if reason is not None:
            return back(reason)
        reaction = (field("reaction") or "").strip().upper()
        if reaction not in REACTIONS:
            return back("reaction")
        try:
            refused = await run_in_threadpool(
                store.accept, token, nonce, reaction,
                _clean(field("comment"), MAX_COMMENT, lines=True),
                _clean(field("name"), MAX_NAME), _clean(field("contact"), MAX_CONTACT))
        except Exception:  # noqa: BLE001 - the visitor gets a calm message, the log the cause
            logger.exception("Public feedback could not be stored")
            return back("limit")
        if refused == "nonce":
            return back("invalid")
        if refused:
            return back("limit")
        logger.info("Public feedback stored")
        return back("ok")

    async def flusher() -> None:
        while True:
            await asyncio.sleep(FLUSH_SECONDS)
            await run_in_threadpool(store.flush_views)

    @asynccontextmanager
    async def lifespan(app):
        store.open()
        task = asyncio.create_task(flusher())
        logger.info("Public demo server ready, folder %s", root)
        try:
            yield
        finally:
            task.cancel()
            store.close()

    async def missing(request: Request, exc) -> Response:
        return not_found()

    app = Starlette(
        routes=[
            Route("/healthz", health, methods=["GET"]),
            Route("/_ps/feedback.css", css, methods=["GET"]),
            Route("/favicon.ico", favicon, methods=["GET"]),
            Route("/robots.txt", robots, methods=["GET"]),
            Route("/d/{token}", slash, methods=["GET"]),
            Route("/d/{token}/", index, methods=["GET"]),
            Route("/d/{token}/feedback", feedback, methods=["POST"]),
            Route("/d/{token}/{path:path}", asset, methods=["GET"]),
        ],
        exception_handlers={404: missing, 405: missing},
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.sites = sites
    app.state.posts = posts
    app.state.started = time.time()
    wrapped = Guard(app, guard.Penalty())
    wrapped.state = app.state  # tests reach the store through the wrapper
    return wrapped
