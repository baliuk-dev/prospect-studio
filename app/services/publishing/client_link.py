"""The one demo link for the client (stage 12.1).

{{demo_link}} in templates, the pre-contact brief and the proposal (editor and PDF) ask
this module, so they always show the same link:

1. the published page on the public demo server (stage 11.6), when the public address is
   set (PUBLIC_DEMO_BASE_URL or the address entered on «Публічні сторінки й відгуки») and
   it is not an address of this computer;
2. otherwise the app's own client link /p/{token} (stage 10), only when PUBLIC_BASE_URL is
   set and is not an address of this computer;
3. otherwise there is no client link: a link that opens only on this computer
   (127.0.0.1, localhost, 0.0.0.0) is never put into a message — the answer says what to
   do instead (publish the demo, set the public address).

Nothing here changes data and nothing is requested over the network.
"""
import ipaddress
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import DemoSite
from app.models.publishing import DemoPublication, PublicationStatus
from app.schemas.publishing import ClientLinkOut
from app.workers.timeutil import as_utc

PUBLISH_HINT = "Опублікуй демо: Demo Studio → вкладка «Клієнту» → «Опублікувати»"
ADDRESS_HINT = ("Посилання відкривається лише на цьому комп'ютері — клієнт його не відкриє. "
                "Вкажи публічну адресу (тунель до публічного сервера) на сторінці "
                "Demo Studio → «Публічні сторінки й відгуки» або PUBLIC_DEMO_BASE_URL у .env")
OUTDATED_HINT = ("Демо змінено після публікації: клієнт побачить попередню версію. "
                 "Онови публікацію (Demo Studio → «Клієнту» → «Оновити публікацію»)")
LABELS = {
    "publication": "Публічна сторінка",
    "share": "Посилання застосунку (PUBLIC_BASE_URL)",
    "local_only": "Лише на цьому комп'ютері",
    "not_published": "Демо не опубліковане",
    "no_demo": "Демо-сайту ще немає",
}


def is_local(url: Optional[str]) -> bool:
    """True for an address that opens only on this computer (or nowhere)."""
    if not url:
        return True
    try:
        host = (urlsplit(url).hostname or "").strip().lower().rstrip(".")
    except ValueError:
        return True
    if not host or host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def _tables(db: Session) -> tuple[bool, bool]:
    """(demo tables, publication tables) of this database version."""
    from app.services.demo_studio.ownership import demo_tables_ready
    from app.services.publishing.common import ready

    demos = demo_tables_ready(db)
    return demos, demos and ready(db)


def _publication_link(db: Session, settings: Settings, row: DemoPublication,
                      demo: DemoSite) -> tuple[Optional[ClientLinkOut], str]:
    """(ready answer or None, the page address)."""
    from app.services.publishing.common import page_url, public_base

    base, source = public_base(db, settings)
    url = page_url(base, row.token)
    if source == "local" or is_local(url):
        return None, url
    outdated = row.demo_revision != demo.revision
    return ClientLinkOut(
        state="ready", url=url, kind="publication", demo_id=demo.id, demo_title=demo.title,
        outdated=outdated, published_at=as_utc(row.published_at),
        label=LABELS["publication"], hint=OUTDATED_HINT if outdated else None), url


def _share_link(settings: Settings, demo: DemoSite,
                origin: Optional[str]) -> tuple[Optional[ClientLinkOut], str]:
    from app.services.demo_studio.sharing import base_url, link_path

    base, external = base_url(settings, origin)
    url = base + link_path(demo.public_slug)
    if not external or is_local(url):
        return None, url
    return ClientLinkOut(state="ready", url=url, kind="share", demo_id=demo.id,
                         demo_title=demo.title, label=LABELS["share"]), url


def _missing(demo: Optional[DemoSite], local_url: Optional[str],
             published_locally: bool) -> ClientLinkOut:
    if demo is None:
        return ClientLinkOut(state="no_demo", label=LABELS["no_demo"],
                             hint="Створи демо-сайт і опублікуй його: Demo Studio → "
                                  "«Клієнту» → «Опублікувати»")
    if local_url and published_locally:
        hint = ADDRESS_HINT
    elif local_url:
        hint = (f"Внутрішнє посилання застосунку відкривається лише на цьому комп'ютері. "
                f"{PUBLISH_HINT} і вкажи публічну адресу на сторінці "
                f"«Публічні сторінки й відгуки»")
    else:
        hint = f"Демо-сайт є, але ще не опублікований для клієнта. {PUBLISH_HINT}"
    return ClientLinkOut(state="local_only" if local_url else "not_published",
                         demo_id=demo.id, demo_title=demo.title, local_url=local_url,
                         label=LABELS["local_only" if local_url else "not_published"],
                         hint=hint)


def for_demo(db: Session, settings: Settings, demo: DemoSite,
             origin: Optional[str] = None) -> ClientLinkOut:
    """The client link of one demo (a proposal names its demo)."""
    _, with_publications = _tables(db)
    local_url, published_locally = None, False
    if with_publications:
        row = db.scalar(select(DemoPublication).where(
            DemoPublication.demo_site_id == demo.id,
            DemoPublication.status == PublicationStatus.PUBLISHED))
        if row is not None:
            found, local_url = _publication_link(db, settings, row, demo)
            if found is not None:
                return found
            published_locally = True
    if demo.is_public and demo.public_slug:
        found, url = _share_link(settings, demo, origin)
        if found is not None:
            return found
        local_url = local_url or url
    return _missing(demo, local_url, published_locally)


def for_business(db: Session, settings: Settings, business_id: int,
                 origin: Optional[str] = None) -> ClientLinkOut:
    """The client link of a lead: its latest published page, else its latest shared demo."""
    with_demos, with_publications = _tables(db)
    if not with_demos:
        return _missing(None, None, False)
    local_url, published_locally, local_demo = None, False, None
    if with_publications:
        found_row = db.execute(
            select(DemoPublication, DemoSite)
            .join(DemoSite, DemoSite.id == DemoPublication.demo_site_id)
            .where(DemoPublication.business_id == business_id,
                   DemoPublication.status == PublicationStatus.PUBLISHED)
            .order_by(DemoPublication.updated_at.desc(), DemoPublication.id.desc())
            .limit(1)).first()
        if found_row is not None:
            row, demo = found_row
            found, local_url = _publication_link(db, settings, row, demo)
            if found is not None:
                return found
            published_locally, local_demo = True, demo
    shared = db.scalar(select(DemoSite).where(
        DemoSite.business_id == business_id, DemoSite.is_public.is_(True),
        DemoSite.public_slug.is_not(None))
        .order_by(DemoSite.updated_at.desc(), DemoSite.id.desc()).limit(1))
    if shared is not None:
        found, url = _share_link(settings, shared, origin)
        if found is not None:
            return found
        if local_url is None:
            local_url, local_demo = url, shared
    demo = local_demo or db.scalar(
        select(DemoSite).where(DemoSite.business_id == business_id)
        .order_by(DemoSite.updated_at.desc(), DemoSite.id.desc()).limit(1))
    return _missing(demo, local_url, published_locally)
