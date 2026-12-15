"""Client links (stage 10): GET /p/{token} and its images. Read-only, no API access.

The page is the saved demo in public mode, sandboxed (an opaque origin: its scripts cannot
read the app or its cookies), not indexed, not cached, never framed. Any unknown,
disabled or malformed token gets the same plain 404 page. Tokens are hidden in the
logs (app.core.logging.redact).
"""
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy.orm import Session

from app.api.routes.demo_studio import PREVIEW_SANDBOX, request_origin
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.database.session import get_db
from app.services.demo_studio import service, sharing
from app.services.demo_studio.renderer import csp_hash

router = APIRouter(include_in_schema=False)

COMMON = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
          "X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store",
          "X-Frame-Options": "DENY"}
_STYLE = ("body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px/1.5 "
          "system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:#f6f7fb;"
          "color:#1d2233}main{max-width:420px;padding:32px;text-align:center}"
          "h1{font-size:22px;margin:0 0 8px}p{margin:0;color:#5b6275}")
NOT_FOUND_HTML = (
    "<!doctype html><html lang=\"uk\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    "<meta name=\"robots\" content=\"noindex, nofollow\"><title>Посилання недоступне</title>"
    f"<style>{_STYLE}</style></head><body><main><h1>Посилання недоступне</h1>"
    "<p>Посилання недійсне або вимкнене. Попроси нове посилання в того, хто його "
    "надіслав.</p></main></body></html>")
NOT_FOUND_HEADERS = {**COMMON, "Content-Security-Policy":
                     f"default-src 'none'; style-src {csp_hash(_STYLE)}; "
                     "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}


def not_found() -> HTMLResponse:
    return HTMLResponse(NOT_FOUND_HTML, status_code=404, headers=NOT_FOUND_HEADERS)


def image_sources(request: Request) -> str:
    """Where the page's images come from: this address and PUBLIC_BASE_URL (behind a
    tunnel or proxy the browser sees that one)."""
    sources = ["'self'"]
    origin = request_origin(request)
    if origin:
        sources.append(origin)
    base = get_settings().public_base_url
    if base:
        parts = urlsplit(base)
        sources.append(f"{parts.scheme}://{parts.netloc}")
    return " ".join(dict.fromkeys(sources))


@router.get("/p/{token}", response_class=HTMLResponse)
def public_demo(token: str, request: Request, db: Session = Depends(get_db)):
    try:
        demo = sharing.find_public(db, token)
        result = sharing.public_page(db, demo, image_sources(request), origin=request_origin(request))
    except NotFoundError:
        return not_found()
    policy = result.csp.rsplit("; frame-ancestors", 1)[0]
    return HTMLResponse(result.html, headers={
        **COMMON,
        "Content-Security-Policy": f"{policy}; frame-ancestors 'none'; {PREVIEW_SANDBOX}",
    })


@router.get("/p/{token}/media/{asset_id}")
def public_media(token: str, asset_id: str, db: Session = Depends(get_db)):
    if not asset_id.isdigit() or len(asset_id) > 9:
        return not_found()
    try:
        demo = sharing.find_public(db, token)
        asset = sharing.public_asset(db, demo, int(asset_id))
        path = service.asset_path(get_settings(), asset)
    except NotFoundError:
        return not_found()
    return FileResponse(path, media_type=asset.mime, content_disposition_type="inline",
                        headers={**COMMON, "Cache-Control": "private, no-store",
                                 "Content-Security-Policy": "default-src 'none'; sandbox",
                                 "Cross-Origin-Resource-Policy": "cross-origin"})
