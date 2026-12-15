"""Client links (stage 10): /p/{token} shows the saved demo as a clean site.

The token is 32 random bytes (secrets.token_urlsafe, 256 bits), stored in
demo_sites.public_slug; the link works while is_public is true. Disabling clears the
token (an old link never comes back), "new link" replaces it. The demo id is never
part of a public URL, so other demos cannot be reached by trying ids.

The public page gets only what the renderer shows from the demo's own spec (its copy of
the business data): no CRM status, priority, notes, interactions, reminders or ids.
Images are served from /p/{token}/media/{n} only when the saved spec uses them.

The app runs on the user's computer: without PUBLIC_BASE_URL the link is built from the
local address and opens only where the app runs. Nothing is exposed automatically.
"""
import logging
import re
import secrets
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.models import DemoAsset, DemoSite
from app.models.crm import ActivityEntity
from app.models.mixins import utcnow
from app.schemas.demo_studio import ShareOut
from app.services.crm import activity
from app.services.demo_studio import service
from app.services.demo_studio.renderer import AssetRef, RenderResult, render_site
from app.services.demo_studio2.dispatch import is_v2
from app.services.demo_studio.spec import spec_json
from app.workers.timeutil import as_utc

logger = logging.getLogger(__name__)

TOKEN_BYTES = 32
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
LOOPBACK = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|\[::1\]|::1)$", re.IGNORECASE)


def new_token(db: Session) -> str:
    for _ in range(5):
        token = secrets.token_urlsafe(TOKEN_BYTES)
        if not db.scalar(select(DemoSite.id).where(DemoSite.public_slug == token)):
            return token
    raise RuntimeError("could not make a unique token")  # practically impossible


def base_url(settings: Settings, origin: Optional[str]) -> tuple[str, bool]:
    """(base, external): PUBLIC_BASE_URL when set, else the address the app is opened by."""
    if settings.public_base_url:
        return settings.public_base_url, True
    return origin or f"http://{settings.host}:{settings.port}", False


def link_path(token: str) -> str:
    return f"/p/{token}"


def share_out(demo: DemoSite, settings: Settings, origin: Optional[str]) -> ShareOut:
    base, external = base_url(settings, origin)
    host = urlsplit(base).hostname or ""
    active = bool(demo.is_public and demo.public_slug)
    return ShareOut(
        active=active, url=(base + link_path(demo.public_slug)) if active else None,
        created_at=as_utc(demo.public_created_at) if active else None,
        disabled_at=as_utc(demo.public_disabled_at),
        external=external, base_url=base,
        local_only=not external or bool(LOOPBACK.match(host)))


def create_link(db: Session, demo: DemoSite) -> DemoSite:
    """An active link stays as it is (creating twice gives the same link)."""
    if demo.is_public and demo.public_slug:
        return demo
    demo.public_slug = new_token(db)
    demo.is_public = True
    demo.public_created_at = utcnow()
    activity.log(db, demo.business_id, ActivityEntity.DEMO, "shared", entity_id=demo.id,
                 new=demo.title)
    db.commit()
    logger.info("Demo site %s: client link created", demo.id)
    return demo


def rotate_link(db: Session, demo: DemoSite) -> DemoSite:
    """A new token; the previous link stops working at once."""
    demo.public_slug = new_token(db)
    demo.is_public = True
    demo.public_created_at = utcnow()
    activity.log(db, demo.business_id, ActivityEntity.DEMO, "link_rotated",
                 entity_id=demo.id, new=demo.title)
    db.commit()
    logger.info("Demo site %s: client link replaced", demo.id)
    return demo


def disable_link(db: Session, demo: DemoSite) -> DemoSite:
    if not (demo.is_public or demo.public_slug):
        return demo
    demo.public_slug = None
    demo.is_public = False
    demo.public_disabled_at = utcnow()
    activity.log(db, demo.business_id, ActivityEntity.DEMO, "unshared", entity_id=demo.id,
                 new=demo.title)
    db.commit()
    logger.info("Demo site %s: client link disabled", demo.id)
    return demo


def find_public(db: Session, token: str) -> DemoSite:
    """The demo of an active link; one NotFoundError for any other case (unknown,
    disabled, malformed): the answer tells nothing about which demos exist."""
    if not TOKEN_PATTERN.match(token or "") or not service.demo_tables_ready(db):
        raise NotFoundError("Посилання недійсне або вимкнене")
    demo = db.scalar(select(DemoSite).where(DemoSite.public_slug == token,
                                            DemoSite.is_public.is_(True)))
    if demo is None or not secrets.compare_digest(demo.public_slug or "", token):
        raise NotFoundError("Посилання недійсне або вимкнене")
    return demo


def public_page(db: Session, demo: DemoSite, img_src: str, origin: Optional[str] = None) -> RenderResult:
    """The saved spec, public mode (no hints, empty sections skipped). Image URLs are
    relative to /p/{token} (works behind PUBLIC_BASE_URL with a path prefix too).
    Demo Studio 2.0: a format-2 demo is rendered by the library renderer; `origin` (the
    address the client opened) is where its library files are loaded from."""
    if is_v2(demo.site_spec):
        from app.services.demo_studio2 import service2
        return service2.public_page(db, demo, img_src, origin, service.asset_refs(demo.site_spec))
    spec = service.parse_spec(demo.site_spec, business_id=demo.business_id)
    used = service.asset_refs(spec_json(spec))
    refs = {}
    for asset in service.demo_assets(db, demo.id, hidden=True):
        if asset.id in used:
            refs[asset.id] = AssetRef(url=f"{demo.public_slug}/media/{asset.id}",
                                      width=asset.width, height=asset.height)
    return render_site(spec, mode="public", assets=refs, img_src=img_src)


def public_asset(db: Session, demo: DemoSite, asset_id: int) -> DemoAsset:
    """Only an image the saved spec shows (never other files of the demo)."""
    asset = db.get(DemoAsset, asset_id)
    if (asset is None or asset.demo_site_id != demo.id
            or asset_id not in service.asset_refs(demo.site_spec or {})):
        raise NotFoundError("Фото не знайдено")
    return asset
