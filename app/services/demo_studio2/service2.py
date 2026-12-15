"""Format-2 demos in the app: creation, parsing, preview, client link, ZIP / publication bundle.

The pinned TemplateRef of a demo is decided at creation and never changes: a save, a restore
or a duplicate must keep the same template id, version and package hash; the version is
reproduced exactly from the library (snapshot.take re-reads and re-hashes every byte) and
refused if the library no longer has it unchanged.
"""
import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ValidationAppError
from app.models import Business, DemoAsset, DemoSite, DemoVersion
from app.models.crm import ActivityEntity
from app.models.demo import DemoStatus, VersionKind
from app.services.crm import activity
from app.services.crm.common import get_lead
from app.services.demo_studio import assets as files
from app.services.demo_studio.generator import business_snapshot
from app.services.demo_studio.history import content_hash
from app.services.demo_studio.renderer import AssetRef
from app.services.demo_studio.spec import SpecError
from app.services.demo_studio2 import library
from app.services.demo_studio2.generate2 import new_spec
from app.services.demo_studio2.render2 import render
from app.services.demo_studio2.spec2 import LibrarySpec, check_against, load
from app.services.template_library.errors import LibraryError
from app.services.template_library.snapshot import Snapshot, TemplateRef, take

logger = logging.getLogger(__name__)
INITIAL_NOTE = "Створено з шаблону бібліотеки"


class TemplateUnavailableError(AppError):
    status_code = 409
    code = "template_unavailable"


def snapshot_for(ref: TemplateRef) -> Snapshot:
    try:
        return take(library.registry(), ref)
    except LibraryError as exc:
        raise TemplateUnavailableError(
            f"Шаблон {ref.id} {ref.version} недоступний або змінений: демо не можна відтворити точно. "
            + "; ".join(exc.problems[:2])) from exc


def parse(data, *, business_id: Optional[int] = None) -> LibrarySpec:
    """A v2 spec validated by the model AND against its pinned template version (SpecError)."""
    if business_id is not None and isinstance(data, dict) and isinstance(data.get("business"), dict):
        data = {**data, "business": {**data["business"], "id": business_id}}
    spec = load(data)
    ref = TemplateRef(spec.library.template, spec.library.version, spec.library.package_hash)
    check_against(spec, snapshot_for(ref).manifest())
    return spec


def same_template(stored: dict, data: dict) -> None:
    """A save / restore may not switch the template, its version or its hash."""
    if (stored or {}).get("library") != data.get("library"):
        raise ValidationAppError("Шаблон демо змінювати не можна: для іншого шаблону створіть нове демо",
                                 code="template_pinned")


def catalog_rows() -> list[dict]:
    return library.registry().catalog()


def create_demo(db: Session, *, business_id: int, template: str, version: Optional[str] = None,
                palette: Optional[str] = None, title: Optional[str] = None, now: Optional[datetime] = None) -> DemoSite:
    registry = library.registry()
    try:
        entry = registry.get_template(template, version) if version else registry.latest(template)
    except LibraryError as exc:
        raise ValidationAppError(str(exc), code="template_not_found") from exc
    ref = TemplateRef(entry.key.id, entry.key.version, entry.package_hash)
    snapshot = snapshot_for(ref)
    if palette and palette not in snapshot.manifest()["palettes"]:
        raise ValidationAppError(f"У шаблоні немає палітри «{palette}»", code="invalid_palette")
    business = get_lead(db, business_id)
    snap = business_snapshot(db, business)
    try:
        spec = new_spec(snapshot, snap, palette=palette, category=snap.suggested_template, now=now)
    except SpecError as exc:
        raise ValidationAppError(str(exc), code="invalid_spec", details=exc.errors[:20]) from exc
    return save_new(db, business, snapshot, spec, title)


def save_new(db: Session, business: Business, snapshot: Snapshot, spec: dict, title: Optional[str] = None) -> DemoSite:
    """A new demo row + version 1 ("generated"); never touches another demo."""
    ref, manifest = snapshot.ref, snapshot.manifest()
    demo = DemoSite(business_id=business.id, title=((title or "").strip() or f"{business.name} · {manifest['title']['uk']}")[:200],
                    design_system=ref.id, category_template=spec["category"], status=DemoStatus.DRAFT,
                    schema_version=2, site_spec=spec, revision=1)
    db.add(demo)
    db.flush()
    db.add(DemoVersion(demo_site_id=demo.id, version_no=1, site_spec=spec, kind=VersionKind.GENERATED,
                       note=f"{INITIAL_NOTE} {ref.id} {ref.version}", content_hash=content_hash(spec), revision=1))
    activity.log(db, business.id, ActivityEntity.DEMO, "created", entity_id=demo.id, new=demo.title)
    db.commit()
    logger.info("Demo site %s created from template %s %s", demo.id, ref.id, ref.version)
    return demo


def _refs(db: Session, demo: DemoSite, url) -> dict:
    return {a.id: AssetRef(url=url(a.id), width=a.width, height=a.height)
            for a in db.query(DemoAsset).filter(DemoAsset.demo_site_id == demo.id)}


def render_for(spec: LibrarySpec, **kwargs):
    ref = TemplateRef(spec.library.template, spec.library.version, spec.library.package_hash)
    return render(snapshot_for(ref), spec, **kwargs)


def render_preview(db: Session, demo: DemoSite, data: dict, *, origin, settle, mode, editable, asset_url):
    spec = parse(data, business_id=demo.business_id)
    prefix = origin or ""
    refs = _refs(db, demo, lambda a: prefix + asset_url(demo.id, a))
    real_mode = "editable" if editable and mode == "preview" else mode
    return spec, render_for(spec, mode=real_mode, assets=refs, img_src=origin or "'self'", origin=origin, settle=settle)


def public_page(db: Session, demo: DemoSite, img_src: str, origin: Optional[str], used: set):
    spec = parse(demo.site_spec, business_id=demo.business_id)
    refs = {i: r for i, r in _refs(db, demo, lambda a: f"{demo.public_slug}/media/{a}").items() if i in used}
    return render_for(spec, mode="public", assets=refs, img_src=img_src, origin=origin)


def bundle_result(spec: LibrarySpec, refs: dict):
    return render_for(spec, mode="export", assets=refs)


def readme(spec: LibrarySpec, demo: DemoSite, stem: str, images: int, generated: datetime, extra: list) -> str:
    fonts = sorted({f.path.split("/")[-1] for f in extra if f.path.startswith("assets/fonts/")})
    licenses = sorted(f.path for f in extra if f.path.startswith("assets/licenses/"))
    return "\n".join([
        f"# {spec.business.name} — демосайт", "",
        f"Створено в PROSPECT STUDIO {generated:%d.%m.%Y %H:%M} UTC з шаблону бібліотеки "
        f"`{spec.library.template}` версії {spec.library.version}. Демо №{demo.id}, ревізія {demo.revision}.", "",
        "## Як відкрити", "", "1. Розпакуй архів у будь-яку папку.",
        f"2. Відкрий `{stem}/index.html` у браузері (подвійний клік).", "",
        "Сайт статичний: усі стилі, скрипти, шрифти й зображення лежать в архіві (без CDN та інтернету, "
        "крім зовнішніх посилань на телефон, пошту, мапу й соцмережі бізнесу).", "",
        "## Структура", "", "- `index.html` — сторінка сайту;",
        "- `assets/css/` — стилі (`style.css` — кольори й шрифти демо, решта — шаблону);",
        "- `assets/js/` — скрипти (`main.js` — меню й анімації появи, решта — шаблону);",
        f"- `assets/fonts/` — шрифти ({len(fonts)} файлів);", f"- `assets/images/` — фото сайту ({images} шт.) і зображення шаблону;",
        "- `assets/licenses/` — ліцензії шрифтів і стороннього коду (мають лежати поруч із ними);", "",
        "## Ліцензії", "", *(f"- `{p}`" for p in licenses), "",
        "## Важливо", "", "Це демонстраційна версія. Перед публікацією перевір тексти, контакти й фото.", ""])
