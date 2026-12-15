"""ZIP export of a demo (stage 10): a plain static site that works without the app.

The saved spec is rendered in "export" mode: no CSP meta (a local file has no origin),
CSS and JS as files with relative paths, images copied from the demo's own uploads.
The archive has one folder:

    <id>-<name>-website/
        index.html
        assets/css/style.css
        assets/js/main.js
        assets/images/<section>-<n>.<ext>
        README.md

Every name in the archive is built here from fixed parts, the demo id, an ASCII slug and
an extension from the image type: nothing from the user or the request becomes a path.
Only images shown by the visible sections of the saved spec are added (read through
files.stored_path, which accepts only this demo's generated file names): no other files
of the app, no other demo, no database, no CRM data. The archive is written to a
temporary file in storage/exports (streamed, not built in memory) and deleted after it
has been sent.
"""
import logging
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.text import transliterate
from app.models import Business, DemoAsset, DemoSite
from app.models.crm import ActivityEntity
from app.services.crm import activity
from app.services.demo_studio import assets as files
from app.services.demo_studio import service
from app.services.demo_studio.assets import MIME_EXTENSION
from app.services.demo_studio.designs import DESIGNS
from app.services.demo_studio.renderer import AssetRef, RenderResult, map_url, render_site
from app.services.demo_studio.sections import image_paths
from app.services.demo_studio.spec import SiteSpec, spec_json
from app.services.demo_studio2.dispatch import is_v2
from app.services.exports.files import (
    PREFIX,
    ExportFailedError,
    cleanup_stale,
    exports_dir,
    remove_quietly,
)

logger = logging.getLogger(__name__)

ZIP_MEDIA_TYPE = "application/zip"
_SLUG = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class ExportFile:
    path: Path
    filename: str
    images: int


def export_stem(demo: DemoSite, business: Optional[Business]) -> str:
    """ASCII name without an extension: <id>-<business or title>-website."""
    name = business.name if business is not None and business.name else demo.title
    slug = _SLUG.sub("-", transliterate(name or "")).strip("-")[:40].strip("-")
    return f"{demo.id}-{slug or 'demo'}-website"


def site_images(spec: SiteSpec) -> list[tuple[int, str]]:
    """(asset id, base name) of the images the visible sections show, in page order:
    hero-1, gallery-1, gallery-2, ... An image used twice is listed once."""
    seen: dict[int, str] = {}
    counters: dict[str, int] = {}
    for section in spec_json(spec)["sections"]:
        if not section.get("visible", True):
            continue
        kind, content = section["type"], section.get("content") or {}
        for path in image_paths(kind):
            values = [content.get(path[0])] if len(path) == 1 else [
                item.get(path[1]) for item in content.get(path[0]) or []
                if isinstance(item, dict)]
            for value in values:
                if isinstance(value, int) and not isinstance(value, bool) \
                        and value not in seen:
                    counters[kind] = counters.get(kind, 0) + 1
                    seen[value] = f"{kind}-{counters[kind]}"
    return list(seen.items())


def readme(spec: SiteSpec, demo: DemoSite, stem: str, images: int,
           generated: datetime) -> str:
    design = DESIGNS.get(spec.design_system)
    design_label = design.label if design is not None else spec.design_system
    has_map = bool(map_url(spec.business))
    links = []
    if spec.business.phones:
        links.append("- телефон (`tel:`) — відкриває дзвінок на телефоні;")
    if spec.business.emails:
        links.append("- email (`mailto:`) — відкриває поштову програму;")
    if has_map:
        links.append("- «Маршрут» / «Відкрити на мапі» — відкриває Google Maps у новій "
                     "вкладці (потрібен інтернет);")
    if spec.business.website or spec.business.socials:
        links.append("- сайт і соцмережі бізнесу — звичайні зовнішні посилання.")
    if not links:
        links.append("- немає (усі ресурси — в архіві).")
    return "\n".join([
        f"# {spec.business.name} — демосайт",
        "",
        f"Створено в PROSPECT STUDIO {generated:%d.%m.%Y %H:%M} UTC. Дизайн: "
        f"{design_label}. Демо №{demo.id}, ревізія {demo.revision}.",
        "",
        "## Як відкрити",
        "",
        "1. Розпакуй архів у будь-яку папку.",
        f"2. Відкрий `{stem}/index.html` у браузері (подвійний клік).",
        "",
        "Сайт статичний: не потрібні PROSPECT STUDIO, Python, база даних чи інтернет "
        "(крім зовнішніх посилань нижче). Шляхи до файлів відносні — папку можна "
        "переносити й перейменовувати.",
        "",
        "## Структура",
        "",
        "- `index.html` — сторінка сайту;",
        "- `assets/css/style.css` — стилі дизайну й палітри;",
        "- `assets/js/main.js` — анімації, мобільне меню, FAQ, галерея (без запитів у "
        "мережу);",
        f"- `assets/images/` — фото сайту ({images} шт.);",
        "- `README.md` — цей файл.",
        "",
        "## Як розмістити в інтернеті",
        "",
        "Завантаж вміст папки на будь-який статичний хостинг (Netlify Drop, GitHub Pages, "
        "Cloudflare Pages, звичайний хостинг через FTP) так, щоб `index.html` був у "
        "корені сайту. Збирати чи налаштовувати нічого не треба.",
        "",
        "## Зовнішні залежності",
        "",
        "Шрифти — системні (без Google Fonts), іконки вбудовані в HTML як SVG, "
        "API-ключі не потрібні. Зовнішні посилання:",
        "",
        *links,
        "",
        "## Форми",
        "",
        "На сайті немає форм, що надсилають дані: запис і зв'язок — через телефон, email, "
        "месенджери чи сайт бізнесу, якщо вони вказані.",
        "",
        "## Важливо",
        "",
        "Це демонстраційна версія. Перед публікацією перевір тексти, контакти й фото та "
        "переконайся, що маєш право використовувати зображення.",
        "",
    ])


@dataclass(frozen=True)
class SiteBundle:
    """The saved demo as static files: the rendered page and its images on disk."""
    spec: SiteSpec
    business: Optional[Business]
    result: RenderResult
    images: list  # (file name under assets/images/, source path)
    # Demo Studio 2.0: library files of a format-2 demo (fonts, template CSS / JS, images,
    # licences) as ExportFile(path, data, mime). Always empty for an old demo.
    extra: tuple = ()


def site_bundle(db: Session, settings: Settings, demo: DemoSite) -> SiteBundle:
    """The static site of the saved demo (shared by the ZIP export and, since stage 11.6,
    the publication on the public demo server)."""
    business = db.get(Business, demo.business_id)
    spec = service.parse_spec(demo.site_spec, business_id=demo.business_id)
    own = {a.id: a for a in db.query(DemoAsset).filter(DemoAsset.demo_site_id == demo.id)}
    images: list[tuple[str, Path]] = []
    refs: dict[int, AssetRef] = {}
    for asset_id, base in site_images(spec):
        asset = own.get(asset_id)
        extension = MIME_EXTENSION.get(asset.mime) if asset is not None else None
        if extension is None:
            continue
        try:
            source = files.stored_path(settings, demo.id, asset.filename_stored)
        except AppError:
            continue
        if not source.is_file():
            logger.warning("Demo site %s: image %s is missing on disk", demo.id, asset_id)
            continue
        name = f"{base}.{extension}"
        images.append((name, source))
        refs[asset_id] = AssetRef(url=f"assets/images/{name}", width=asset.width,
                                  height=asset.height)
    if is_v2(demo.site_spec):    # Demo Studio 2.0: the library renderer + its files
        from app.services.demo_studio2 import service2
        result = service2.bundle_result(spec, refs)
        return SiteBundle(spec=spec, business=business, result=result, images=images,
                          extra=tuple(result.files))
    result = render_site(spec, mode="export", assets=refs)
    return SiteBundle(spec=spec, business=business, result=result, images=images)


def build_zip(db: Session, settings: Settings, demo: DemoSite) -> ExportFile:
    """The archive of the saved demo in a temporary file (delete it after sending)."""
    bundle = site_bundle(db, settings, demo)
    spec, result, images = bundle.spec, bundle.result, bundle.images
    stem = export_stem(demo, bundle.business)
    generated = datetime.now(timezone.utc)

    directory = exports_dir()
    cleanup_stale(directory)
    handle, temp_name = tempfile.mkstemp(prefix=PREFIX, suffix=".zip", dir=directory)
    os.close(handle)
    path = Path(temp_name)
    stamp = generated.timetuple()[:6]

    def text(archive: zipfile.ZipFile, name: str, content: str) -> None:
        info = zipfile.ZipInfo(f"{stem}/{name}", date_time=stamp)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        archive.writestr(info, content.encode("utf-8"))

    try:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            text(archive, "index.html", result.html)
            text(archive, "assets/css/style.css", result.css)
            text(archive, "assets/js/main.js", result.js)
            for name, source in images:
                # Images are compressed already: stored as they are, read from disk in
                # chunks by zipfile (the archive is never held in memory).
                archive.write(source, f"{stem}/assets/images/{name}",
                              compress_type=zipfile.ZIP_STORED)
            for item in bundle.extra:            # Demo Studio 2.0 only (empty for old demos)
                info = zipfile.ZipInfo(f"{stem}/{item.path}", date_time=stamp)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                archive.writestr(info, item.data)
            if bundle.extra or is_v2(demo.site_spec):
                from app.services.demo_studio2 import service2
                text(archive, "README.md", service2.readme(spec, demo, stem, len(images), generated,
                                                           list(bundle.extra)))
            else:
                text(archive, "README.md", readme(spec, demo, stem, len(images), generated))
    except Exception as exc:
        remove_quietly(path)
        logger.exception("Demo site %s: ZIP export failed", demo.id)
        raise ExportFailedError("Не вдалося сформувати ZIP. Подробиці — у журналі "
                                "застосунку.") from exc
    activity.log(db, demo.business_id, ActivityEntity.DEMO, "exported", entity_id=demo.id,
                 new=demo.title)
    db.commit()
    logger.info("Demo site %s: exported to ZIP (%s images)", demo.id, len(images))
    return ExportFile(path=path, filename=f"{stem}.zip", images=len(images))
