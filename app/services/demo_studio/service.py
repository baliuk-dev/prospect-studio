"""Demo sites in the database: list, create (generation), save, duplicate, delete,
previews, uploaded images and the saved version history. Route handlers stay thin; the
browser only edits the spec and posts it back, every rule (validation, generation,
restyling) lives in Python.

Saving: demo_sites.site_spec is the working state; each save must name the revision it
started from (optimistic locking: an older revision gets 409 stale_revision, nothing is
overwritten). Every save that changes the content adds a version (a full snapshot in
demo_versions, stage 10); saving unchanged content adds nothing. Restoring a version
writes its snapshot as the working state and adds one more version, the newer ones stay.
At most DEMO_MAX_VERSIONS versions are kept (the oldest go). A photo removed from the
demo stays on disk, hidden, while a kept version still shows it.
"""
import logging
from dataclasses import dataclass
from typing import Optional

from fastapi import UploadFile
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationAppError
from app.models import Business, DemoAsset, DemoSite, DemoVersion
from app.models.crm import ActivityEntity
from app.models.demo import DemoStatus, VersionKind
from app.models.mixins import utcnow
from app.schemas.demo_studio import (
    AssetOut,
    BusinessDataOut,
    DemoCreate,
    DemoDetail,
    DemoList,
    DemoRow,
    GenerateOut,
    VersionOut,
)
from app.services.crm import activity
from app.services.crm.common import get_lead
from app.services.deduplication.normalize import normalize_name
from app.services.demo_studio import assets as files
from app.services.demo_studio.designs import DESIGNS, get_design
from app.services.demo_studio.generator import (
    business_snapshot,
    generate_spec,
    pick_template,
)
from app.services.demo_studio.history import content_hash, describe_changes
from app.services.demo_studio.optimize import optimize_upload
from app.services.demo_studio.ownership import demo_tables_ready
from app.services.demo_studio.recipes import TEMPLATES
from app.services.demo_studio.renderer import AssetRef, RenderResult, render_site
from app.services.demo_studio.sections import LIMITS, SECTION_TYPES, image_paths
from app.services.demo_studio.spec import SCHEMA_VERSION, SiteSpec, SpecError, load_spec, spec_json
from app.services.demo_studio2.dispatch import is_v2
from app.workers.timeutil import as_utc

logger = logging.getLogger(__name__)

INITIAL_NOTE = "Початкова генерація"
STAGE9_NOTE = "Початкова версія — Stage 9"
SORTS = ("updated", "created", "title", "business")
UPGRADE_HINT = ("База даних не оновлена до версії 1.0.0 (немає таблиць або нових колонок "
                "Demo Studio). Виконай: .\\.venv\\Scripts\\python.exe -m alembic upgrade head")


class SchemaOutdatedError(AppError):
    status_code = 503
    code = "schema_outdated"


def ensure_schema(db: Session) -> None:
    if not demo_tables_ready(db):
        raise SchemaOutdatedError(UPGRADE_HINT)


# ---------- spec helpers ----------

def parse_spec(data, *, business_id: Optional[int] = None) -> SiteSpec:
    """Validate a spec from the client (or the database). 422 invalid_spec with readable
    errors; a spec never reaches the renderer unvalidated."""
    if is_v2(data):   # Demo Studio 2.0: format 2 is checked against its pinned template version
        from app.services.demo_studio2 import service2
        try:
            return service2.parse(data, business_id=business_id)
        except SpecError as exc:
            raise ValidationAppError(str(exc), code="invalid_spec", details=exc.errors[:20]) from exc
    if business_id is not None and isinstance(data, dict) and isinstance(data.get("business"),
                                                                         dict):
        data = {**data, "business": {**data["business"], "id": business_id}}
    try:
        return load_spec(data)
    except SpecError as exc:
        raise ValidationAppError(str(exc), code="invalid_spec", details=exc.errors[:20]) from exc


def asset_refs(spec_data: dict) -> set[int]:
    """Ids of uploaded images referenced by sections of a (validated) spec."""
    refs: set[int] = set()
    for section in spec_data.get("sections") or []:
        content = section.get("content") or {}
        for path in image_paths(section["type"]):
            values = [content.get(path[0])] if len(path) == 1 else [
                item.get(path[1]) for item in content.get(path[0]) or []
                if isinstance(item, dict)]
            refs.update(v for v in values if isinstance(v, int) and not isinstance(v, bool))
    return refs


def remap_assets(spec_data: dict, mapping: dict) -> dict:
    """Replace image ids by mapping (id -> new id or None) in place; returns the spec."""
    for section in spec_data.get("sections") or []:
        content = section.get("content") or {}
        for path in image_paths(section["type"]):
            if len(path) == 1:
                if content.get(path[0]) in mapping:
                    content[path[0]] = mapping[content[path[0]]]
                continue
            for item in content.get(path[0]) or []:
                if isinstance(item, dict) and item.get(path[1]) in mapping:
                    item[path[1]] = mapping[item[path[1]]]
    return spec_data


def asset_usage(spec_data: dict, asset_id: int) -> list[str]:
    """Titles of sections that show the image."""
    titles = []
    for section in spec_data.get("sections") or []:
        if asset_id in asset_refs({"sections": [section]}):
            titles.append(section.get("title") or SECTION_TYPES[section["type"]].label)
    return titles


# ---------- rows ----------

def asset_url(demo_id: int, asset_id: int) -> str:
    return f"/api/demo-studio/demos/{demo_id}/assets/{asset_id}/file"


def asset_out(asset: DemoAsset) -> AssetOut:
    return AssetOut(id=asset.id, url=asset_url(asset.demo_site_id, asset.id),
                    original_name=asset.original_name, mime=asset.mime, size=asset.size,
                    width=asset.width, height=asset.height, created_at=as_utc(asset.created_at))


def _label(catalog: dict, key: str) -> str:
    item = catalog.get(key)
    return item.label if item else key


def demo_row(demo: DemoSite, business: Optional[Business], assets_count: int = 0) -> DemoRow:
    sections = (demo.site_spec or {}).get("sections") or []
    theme = (demo.site_spec or {}).get("theme") or {}
    colors = {key: value for key, value in (theme.get("colors") or {}).items()
              if key in ("background", "surface", "text", "accent", "accent_2")
              and isinstance(value, str)}
    live = business is not None and not business.is_deleted and business.merged_into_id is None
    return DemoRow(
        id=demo.id, title=demo.title, business_id=demo.business_id,
        business_name=business.name if business else None,
        business_city=business.city_name if business else None, business_live=live,
        category_template=demo.category_template,
        template_label=_label(TEMPLATES, demo.category_template),
        design_system=demo.design_system, design_label=_label(DESIGNS, demo.design_system),
        status=demo.status, status_label=DemoStatus.LABELS.get(demo.status, demo.status),
        revision=demo.revision, sections_total=len(sections),
        sections_visible=sum(1 for s in sections if isinstance(s, dict) and s.get("visible")),
        assets_count=assets_count, colors=colors,
        created_at=as_utc(demo.created_at), updated_at=as_utc(demo.updated_at),
    )


def _assets_counts(db: Session, demo_ids: list[int]) -> dict[int, int]:
    if not demo_ids:
        return {}
    rows = db.execute(select(DemoAsset.demo_site_id, func.count(DemoAsset.id))
                      .where(DemoAsset.demo_site_id.in_(demo_ids),
                             DemoAsset.deleted_at.is_(None))
                      .group_by(DemoAsset.demo_site_id))
    return {demo_id: count for demo_id, count in rows}


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_demos(db: Session, *, q: Optional[str] = None, business_id: Optional[int] = None,
               design: Optional[str] = None, template: Optional[str] = None,
               sort: str = "updated", direction: str = "desc", limit: int = 50,
               offset: int = 0) -> DemoList:
    ensure_schema(db)
    conditions = []
    if business_id:
        conditions.append(DemoSite.business_id == business_id)
    if design:
        conditions.append(DemoSite.design_system == design)
    if template:
        conditions.append(DemoSite.category_template == template)
    text = (q or "").strip()
    if text:
        options = [DemoSite.title.like(f"%{_escape_like(text)}%", escape="\\")]
        if text[:1].islower():
            options.append(DemoSite.title.like(f"%{_escape_like(text[:1].upper() + text[1:])}%",
                                               escape="\\"))
        name = normalize_name(text)
        if name:
            options.append(Business.name_normalized.like(f"%{_escape_like(name)}%", escape="\\"))
        if text.isdigit():
            options.append(DemoSite.id == int(text))
        conditions.append(or_(*options))

    base = select(DemoSite, Business).outerjoin(Business, Business.id == DemoSite.business_id)
    total = db.scalar(select(func.count()).select_from(
        base.where(*conditions).with_only_columns(DemoSite.id).subquery())) or 0
    column = {"updated": DemoSite.updated_at, "created": DemoSite.created_at,
              "title": DemoSite.title, "business": Business.name}[sort]
    order = column.asc() if direction == "asc" else column.desc()
    rows = db.execute(base.where(*conditions).order_by(order, DemoSite.id.desc())
                      .limit(limit).offset(offset)).all()
    counts = _assets_counts(db, [demo.id for demo, _ in rows])
    items = [demo_row(demo, business, counts.get(demo.id, 0)) for demo, business in rows]
    return DemoList(items=items, total=total, limit=limit, offset=offset)


def get_demo(db: Session, demo_id: int) -> DemoSite:
    ensure_schema(db)
    demo = db.get(DemoSite, demo_id)
    if demo is None:
        raise NotFoundError("Демо-сайт не знайдено")
    return demo


def demo_assets(db: Session, demo_id: int, *, hidden: bool = False) -> list[DemoAsset]:
    """Photos of a demo. hidden=True includes the ones removed from the demo but kept for
    saved versions (previews of versions, undo of a removal)."""
    query = select(DemoAsset).where(DemoAsset.demo_site_id == demo_id)
    if not hidden:
        query = query.where(DemoAsset.deleted_at.is_(None))
    return list(db.scalars(query.order_by(DemoAsset.id)))


def demo_detail(db: Session, demo: DemoSite) -> DemoDetail:
    ensure_history(db, demo)
    business = db.get(Business, demo.business_id)
    assets = demo_assets(db, demo.id)
    versions = db.execute(select(func.count(DemoVersion.id), func.min(DemoVersion.created_at),
                                 func.max(DemoVersion.created_at),
                                 func.max(DemoVersion.version_no))
                          .where(DemoVersion.demo_site_id == demo.id)).one()
    row = demo_row(demo, business, len(assets))
    return DemoDetail(**row.model_dump(), site_spec=demo.site_spec,
                      assets=[asset_out(a) for a in assets], versions=versions[0] or 0,
                      initial_version_at=as_utc(versions[1]),
                      last_version_at=as_utc(versions[2]), last_version_no=versions[3],
                      shared=bool(demo.is_public and demo.public_slug))


# ---------- generation and creation ----------

def default_title(business_name: str, design_key: str) -> str:
    return f"{business_name} · {get_design(design_key).label}"[:200]


def check_palette(design_key: str, palette: Optional[str]) -> None:
    if palette and palette not in get_design(design_key).palettes:
        raise ValidationAppError(f"У дизайн-системі {get_design(design_key).label} немає "
                                 f"палітри «{palette}»", code="invalid_palette")


def generate(db: Session, *, business_id: int, template: Optional[str], design: str,
             palette: Optional[str] = None) -> GenerateOut:
    """The initial spec for a business (nothing is saved)."""
    check_palette(design, palette)
    snapshot = business_snapshot(db, get_lead(db, business_id))
    template_key = pick_template(snapshot, template)
    spec = generate_spec(snapshot, template_key, design, palette)
    return GenerateOut(spec=spec_json(spec), template=template_key,
                       suggested_template=snapshot.suggested_template, skipped=snapshot.skipped)


def business_data(db: Session, business_id: int) -> BusinessDataOut:
    """Current data of the business, as the spec's business block (for "update from CRM")."""
    snapshot = business_snapshot(db, get_lead(db, business_id))
    return BusinessDataOut(business_id=business_id, business=snapshot.info,
                           description=snapshot.description,
                           category_name=snapshot.category_name,
                           suggested_template=snapshot.suggested_template,
                           skipped=snapshot.skipped)


def create_demos(db: Session, data: DemoCreate) -> list[DemoSite]:
    """One demo, or one per design ("all variants"). The business is only read: its card,
    CRM status, website status and contacts stay as they are."""
    ensure_schema(db)
    designs = list(dict.fromkeys(data.designs)) if data.designs else [data.design]
    palette = data.palette if len(designs) == 1 else None
    check_palette(designs[0], palette)
    business = get_lead(db, data.business_id)
    snapshot = business_snapshot(db, business)
    template_key = pick_template(snapshot, data.template)
    demos = []
    for design_key in designs:
        spec = spec_json(generate_spec(snapshot, template_key, design_key, palette))
        title = (data.title or "").strip()
        if not title:
            title = default_title(business.name, design_key)
        elif len(designs) > 1:
            title = f"{title} · {get_design(design_key).label}"
        demo = DemoSite(business_id=business.id, title=title[:200], design_system=design_key,
                        category_template=template_key, status=DemoStatus.DRAFT,
                        schema_version=SCHEMA_VERSION, site_spec=spec, revision=1)
        db.add(demo)
        db.flush()
        db.add(DemoVersion(demo_site_id=demo.id, version_no=1, site_spec=spec,
                           note=INITIAL_NOTE, kind=VersionKind.GENERATED,
                           content_hash=content_hash(spec), revision=1))
        activity.log(db, business.id, ActivityEntity.DEMO, "created", entity_id=demo.id,
                     new=demo.title)
        demos.append(demo)
    db.commit()
    logger.info("Demo sites %s created for business %s", [d.id for d in demos], business.id)
    return demos


# ---------- editing ----------

def rename_demo(db: Session, demo: DemoSite, title: str) -> DemoSite:
    title = " ".join(title.split())
    if not title:
        raise ValidationAppError("Назва демо не може бути порожньою")
    demo.title = title[:200]
    db.commit()
    return demo


def _stale(db: Session, demo: DemoSite) -> ConflictError:
    db.rollback()
    current = db.get(DemoSite, demo.id)
    db.refresh(current)
    return ConflictError(
        "Демо вже змінено в іншій вкладці або іншим збереженням. Онови сторінку, "
        "щоб не перезаписати новішу версію.", code="stale_revision",
        details={"revision": current.revision,
                 "updated_at": as_utc(current.updated_at).isoformat()})


def _check_assets(db: Session, demo: DemoSite, data: dict) -> list[DemoAsset]:
    """Images referenced by the spec must belong to this demo (hidden ones included: an
    undo or a restore may bring a removed photo back). Returns the hidden ones used."""
    refs = asset_refs(data)
    own = {a.id: a for a in demo_assets(db, demo.id, hidden=True)}
    unknown = refs - set(own)
    if unknown:
        raise ValidationAppError(
            "Секції посилаються на фото, яких немає серед файлів цього демо: "
            + ", ".join(f"#{i}" for i in sorted(unknown)), code="unknown_asset")
    return [own[i] for i in sorted(refs) if own[i].deleted_at is not None]


def _write_spec(db: Session, demo: DemoSite, spec: SiteSpec, data: dict, revision: int,
                *, kind: str, note: str, restored_from: Optional[int] = None) -> None:
    """The atomic "update where revision matches" + a new version (no commit)."""
    result = db.execute(
        update(DemoSite)
        .where(DemoSite.id == demo.id, DemoSite.revision == revision)
        .values(site_spec=data, revision=DemoSite.revision + 1, updated_at=utcnow(),
                design_system=spec.design_system, category_template=spec.category,
                schema_version=spec.schema_version)
        .execution_options(synchronize_session=False))
    if not result.rowcount:
        raise _stale(db, demo)
    db.add(DemoVersion(demo_site_id=demo.id, version_no=_next_version_no(db, demo.id),
                       site_spec=data, note=note[:200], kind=kind,
                       content_hash=content_hash(data), revision=revision + 1,
                       restored_from=restored_from))
    db.flush()


def _same_format(demo: DemoSite, spec_data) -> None:
    """Demo Studio 2.0: no conversion — an old demo stays format 1, a library demo stays on
    its pinned template version (another template = a new demo)."""
    if is_v2(spec_data) != is_v2(demo.site_spec):
        raise ValidationAppError("Формат демо змінювати не можна: старі демо не конвертуються, "
                                 "для шаблону бібліотеки створіть нове демо", code="format_pinned")
    if is_v2(spec_data):
        from app.services.demo_studio2 import service2
        service2.same_template(demo.site_spec, spec_data)


def save_spec(db: Session, demo: DemoSite, spec_data: dict, revision: int,
              settings: Optional[Settings] = None) -> tuple[DemoSite, dict]:
    """Validate and store the working spec. Returns the demo and the normalized spec.
    A save that changes nothing keeps the revision and adds no version."""
    settings = settings or get_settings()
    _same_format(demo, spec_data)
    spec = parse_spec(spec_data, business_id=demo.business_id)
    data = spec_json(spec)
    hidden = _check_assets(db, demo, data)
    if revision != demo.revision:
        db.refresh(demo)
    if revision != demo.revision:
        raise _stale(db, demo)
    ensure_history(db, demo, commit=False)
    if content_hash(data) == content_hash(demo.site_spec):
        db.commit()
        return demo, data
    note = describe_changes(demo.site_spec, data, lambda key: _label(DESIGNS, key))
    _write_spec(db, demo, spec, data, revision, kind=VersionKind.SAVE, note=note)
    for asset in hidden:
        asset.deleted_at = None
    removed = prune_versions(db, demo.id, settings.demo_max_versions)
    db.commit()
    _remove_files(settings, demo.id, removed)
    db.refresh(demo)
    return demo, data


# ---------- version history ----------

def _next_version_no(db: Session, demo_id: int) -> int:
    last = db.scalar(select(func.max(DemoVersion.version_no))
                     .where(DemoVersion.demo_site_id == demo_id))
    return (last or 0) + 1


def latest_version(db: Session, demo_id: int) -> Optional[DemoVersion]:
    return db.scalar(select(DemoVersion).where(DemoVersion.demo_site_id == demo_id)
                     .order_by(DemoVersion.version_no.desc()).limit(1))


def ensure_history(db: Session, demo: DemoSite, *, commit: bool = True) -> None:
    """A demo always has a version with its current state to return to. Migration 0007
    adds "Початкова версія — Stage 9" for demos edited on stage 9; this check covers a
    demo left without any version. Idempotent: it adds nothing when the latest version
    already has the current state (or any version exists)."""
    if db.scalar(select(func.count(DemoVersion.id))
                 .where(DemoVersion.demo_site_id == demo.id)):
        return
    data = demo.site_spec or {}
    db.add(DemoVersion(demo_site_id=demo.id, version_no=1, site_spec=data,
                       note=STAGE9_NOTE, kind=VersionKind.INITIAL,
                       content_hash=content_hash(data), revision=demo.revision))
    if commit:
        db.commit()
    else:
        db.flush()


def version_out(version: DemoVersion, current_hash: str) -> VersionOut:
    spec = version.site_spec or {}
    sections = spec.get("sections") or []
    return VersionOut(
        version_no=version.version_no, kind=version.kind or VersionKind.SAVE,
        kind_label=VersionKind.LABELS.get(version.kind, version.kind or ""),
        note=version.note or "", created_at=as_utc(version.created_at),
        revision=version.revision, restored_from=version.restored_from,
        design_system=spec.get("design_system"),
        design_label=_label(DESIGNS, spec.get("design_system") or ""),
        sections_total=len(sections),
        is_current=(version.content_hash or content_hash(spec)) == current_hash)


def list_versions(db: Session, demo: DemoSite) -> list[VersionOut]:
    """Saved versions, newest first."""
    ensure_history(db, demo)
    current = content_hash(demo.site_spec)
    rows = db.scalars(select(DemoVersion).where(DemoVersion.demo_site_id == demo.id)
                      .order_by(DemoVersion.version_no.desc()))
    return [version_out(v, current) for v in rows]


def get_version(db: Session, demo: DemoSite, version_no: int) -> DemoVersion:
    version = db.scalar(select(DemoVersion).where(DemoVersion.demo_site_id == demo.id,
                                                  DemoVersion.version_no == version_no))
    if version is None:
        raise NotFoundError("Версію не знайдено (можливо, її вже видалено як найстарішу)")
    return version


def restore_version(db: Session, demo: DemoSite, version_no: int, revision: int,
                    settings: Optional[Settings] = None) -> tuple[DemoSite, dict, bool]:
    """Make a saved version the working state. Needs the revision the editor has (409
    stale_revision otherwise: nothing newer is overwritten silently). Adds a version
    "Відновлено версію N"; the other versions stay. Returns (demo, spec, changed)."""
    settings = settings or get_settings()
    version = get_version(db, demo, version_no)
    spec = parse_spec(version.site_spec, business_id=demo.business_id)
    data = spec_json(spec)
    hidden = _check_assets(db, demo, data)
    if revision != demo.revision:
        db.refresh(demo)
    if revision != demo.revision:
        raise _stale(db, demo)
    if content_hash(data) == content_hash(demo.site_spec):
        return demo, data, False
    _write_spec(db, demo, spec, data, revision, kind=VersionKind.RESTORE,
                note=f"Відновлено версію {version_no}", restored_from=version_no)
    for asset in hidden:
        asset.deleted_at = None
    removed = prune_versions(db, demo.id, settings.demo_max_versions)
    db.commit()
    _remove_files(settings, demo.id, removed)
    db.refresh(demo)
    logger.info("Demo site %s: version %s restored", demo.id, version_no)
    return demo, data, True


def prune_versions(db: Session, demo_id: int, keep: int) -> list[str]:
    """Remove the oldest versions beyond `keep` (the working state is in demo_sites and
    is never touched). Hidden photos no longer used by any kept version are removed too:
    returns their file names (deleted from disk after the commit)."""
    numbers = list(db.scalars(select(DemoVersion.version_no)
                              .where(DemoVersion.demo_site_id == demo_id)
                              .order_by(DemoVersion.version_no.desc())))
    if len(numbers) > keep:
        db.execute(delete(DemoVersion).where(DemoVersion.demo_site_id == demo_id,
                                             DemoVersion.version_no < numbers[keep - 1]))
        db.flush()
    return _purge_hidden(db, demo_id)


def _version_refs(db: Session, demo_id: int) -> set[int]:
    refs: set[int] = set()
    for spec in db.scalars(select(DemoVersion.site_spec)
                           .where(DemoVersion.demo_site_id == demo_id)):
        if isinstance(spec, dict):
            refs |= asset_refs(spec)
    return refs


def _purge_hidden(db: Session, demo_id: int) -> list[str]:
    hidden = list(db.scalars(select(DemoAsset).where(DemoAsset.demo_site_id == demo_id,
                                                     DemoAsset.deleted_at.is_not(None))))
    if not hidden:
        return []
    current = db.scalar(select(DemoSite.site_spec).where(DemoSite.id == demo_id)) or {}
    used = _version_refs(db, demo_id) | asset_refs(current)
    removed = []
    for asset in hidden:
        if asset.id not in used:
            removed.append(asset.filename_stored)
            db.delete(asset)
    db.flush()
    return removed


def _remove_files(settings: Settings, demo_id: int, names: list[str]) -> None:
    for name in names:
        files.remove_file(settings, demo_id, name)


def duplicate_demo(db: Session, settings: Settings, demo: DemoSite,
                   title: Optional[str] = None) -> DemoSite:
    """A new independent demo with the same spec and copies of its images."""
    copy_title = (title or "").strip() or f"{demo.title} (копія)"
    clone = DemoSite(business_id=demo.business_id, title=copy_title[:200],
                     design_system=demo.design_system, category_template=demo.category_template,
                     status=DemoStatus.DRAFT, schema_version=demo.schema_version,
                     site_spec=demo.site_spec, revision=1)
    db.add(clone)
    db.flush()
    written: list[str] = []
    try:
        mapping: dict = {}
        for asset in demo_assets(db, demo.id):
            name = files.copy_file(settings, demo.id, asset.filename_stored, clone.id)
            written.append(name)
            copy = DemoAsset(demo_site_id=clone.id, filename_stored=name,
                             original_name=asset.original_name, mime=asset.mime,
                             size=asset.size, width=asset.width, height=asset.height)
            db.add(copy)
            db.flush()
            mapping[asset.id] = copy.id
        spec = remap_assets(spec_json(parse_spec(demo.site_spec)), mapping)
        clone.site_spec = spec
        db.add(DemoVersion(demo_site_id=clone.id, version_no=1, site_spec=spec,
                           note=f"Копія демо #{demo.id}", kind=VersionKind.DUPLICATE,
                           content_hash=content_hash(spec), revision=1))
        activity.log(db, demo.business_id, ActivityEntity.DEMO, "created", entity_id=clone.id,
                     new=clone.title)
        db.commit()
    except BaseException:
        db.rollback()
        for name in written:
            files.remove_file(settings, clone.id, name)
        raise
    return clone


def delete_demo(db: Session, settings: Settings, demo: DemoSite, *, confirm: bool) -> None:
    """Delete a demo with its versions and images (rows and files). Needs confirm=true."""
    if not confirm:
        raise ValidationAppError("Видалення демо-сайту треба підтвердити (confirm=true)",
                                 code="confirmation_required")
    demo_id, business_id, title = demo.id, demo.business_id, demo.title
    from app.services.publishing import service as publishing  # late: publishing -> export

    published = publishing.tokens_of_demo(db, demo_id)  # stage 11.6: its public pages
    db.execute(delete(DemoAsset).where(DemoAsset.demo_site_id == demo_id))
    db.execute(delete(DemoVersion).where(DemoVersion.demo_site_id == demo_id))
    db.delete(demo)
    activity.log(db, business_id, ActivityEntity.DEMO, "deleted", entity_id=demo_id, old=title)
    db.commit()
    files.remove_demo_dir(settings, demo_id)
    publishing.remove_tokens(settings, published)
    logger.info("Demo site %s deleted", demo_id)


# ---------- images ----------

def upload_asset(db: Session, settings: Settings, demo: DemoSite,
                 upload: UploadFile) -> DemoAsset:
    count = db.scalar(select(func.count(DemoAsset.id))
                      .where(DemoAsset.demo_site_id == demo.id,
                             DemoAsset.deleted_at.is_(None))) or 0
    if count >= files.MAX_ASSETS:
        raise ConflictError(f"У демо вже {files.MAX_ASSETS} фото: видали непотрібні",
                            code="too_many_assets")
    max_bytes = settings.demo_max_upload_mb * 1024 * 1024
    data = files.read_limited(upload.file, max_bytes)
    checked = files.check_image(data, filename=upload.filename,
                                declared=upload.content_type, max_bytes=max_bytes)
    data, checked = optimize_upload(data, checked, settings)
    name = files.write_file(settings, demo.id, data, checked.extension)
    asset = DemoAsset(demo_site_id=demo.id, filename_stored=name,
                      original_name=files.clean_original_name(upload.filename),
                      mime=checked.mime, size=checked.size, width=checked.width,
                      height=checked.height)
    try:
        db.add(asset)
        db.commit()
    except BaseException:
        db.rollback()
        files.remove_file(settings, demo.id, name)
        raise
    return asset


def get_asset(db: Session, demo: DemoSite, asset_id: int) -> DemoAsset:
    asset = db.get(DemoAsset, asset_id)
    if asset is None or asset.demo_site_id != demo.id:
        raise NotFoundError("Фото не знайдено")
    return asset


def delete_asset(db: Session, settings: Settings, demo: DemoSite, asset_id: int) -> bool:
    """Remove a photo from the demo. A photo shown by the saved spec cannot be removed
    (409 asset_in_use). One still needed by a saved version is hidden (the file stays for
    previews and restores of that version); otherwise the row and the file are deleted.
    Returns True when the file was deleted."""
    asset = get_asset(db, demo, asset_id)
    if asset.deleted_at is not None:
        raise NotFoundError("Фото не знайдено")
    used = asset_usage(demo.site_spec or {}, asset.id)
    if used:
        raise ConflictError("Фото використовується в секціях: " + ", ".join(used)
                            + ". Прибери його з секцій і збережи демо.",
                            code="asset_in_use", details={"sections": used})
    if asset.id in _version_refs(db, demo.id):
        asset.deleted_at = utcnow()
        db.commit()
        return False
    name = asset.filename_stored
    db.delete(asset)
    db.commit()
    files.remove_file(settings, demo.id, name)
    return True


def asset_path(settings: Settings, asset: DemoAsset):
    path = files.stored_path(settings, asset.demo_site_id, asset.filename_stored)
    if not path.is_file():
        raise NotFoundError("Файл фото не знайдено на диску")
    return path


# ---------- preview ----------

@dataclass(frozen=True)
class Preview:
    result: RenderResult
    spec: SiteSpec


def render_preview(db: Session, demo: DemoSite, spec_data: Optional[dict] = None, *,
                   origin: Optional[str] = None, settle: bool = False,
                   mode: str = "preview", editable: bool = False) -> Preview:
    """Editor preview of the posted (unsaved) spec, or of the saved one. Images of this
    demo only, by absolute URL of the app (the preview runs in an isolated iframe).
    mode="public" is the clean page (no "Додайте…" hints, empty sections skipped): the
    client mode. editable=True adds the visual editing layer (editor preview only)."""
    if is_v2(demo.site_spec) or is_v2(spec_data):   # Demo Studio 2.0: the library renderer
        from app.services.demo_studio2 import service2
        _same_format(demo, demo.site_spec if spec_data is None else spec_data)
        spec, result = service2.render_preview(
            db, demo, demo.site_spec if spec_data is None else spec_data, origin=origin, settle=settle,
            mode=mode, editable=editable, asset_url=asset_url)
        return Preview(result=result, spec=spec)
    spec = parse_spec(demo.site_spec if spec_data is None else spec_data,
                      business_id=demo.business_id)
    prefix = origin or ""
    refs = {a.id: AssetRef(url=prefix + asset_url(demo.id, a.id), width=a.width,
                           height=a.height) for a in demo_assets(db, demo.id, hidden=True)}
    result = render_site(spec, mode=mode, assets=refs, img_src=origin or "'self'",
                         settle=settle, editable=editable and mode == "preview")
    return Preview(result=result, spec=spec)


# ---------- catalog for the editor ----------

def _options(pairs) -> list[dict]:
    return [{"key": key, "label": label} for key, label in pairs]


def catalog(max_upload_mb: int = 5) -> dict:
    """Everything the editor builds its forms from (no rules are duplicated in JS)."""
    from app.services.demo_studio import icons, sections, spec
    from app.services.demo_studio.recipes import PRESETS
    from app.services.demo_studio.spec import FONTS

    return {
        "schema_version": SCHEMA_VERSION,
        "sections": [SECTION_TYPES[key].describe() for key in sections.SECTION_KEYS],
        "presets": {key: {"labels": value.get("labels", {}),
                          "placeholders": value.get("placeholders", {})}
                    for key, value in PRESETS.items()},
        "settings": {
            "background": _options(sections.BACKGROUNDS), "align": _options(sections.ALIGNS),
            "width": _options(sections.WIDTHS), "spacing": _options(sections.SPACINGS),
            "columns": [{"key": n, "label": str(n)} for n in (2, 3, 4)],
        },
        "animation": {
            "effects": _options(sections.EFFECTS), "durations": _options(sections.DURATIONS),
            "hovers": _options(sections.HOVERS),
            "intensity": _options((("subtle", "Делікатно"), ("normal", "Звичайно"),
                                   ("expressive", "Виразно"))),
        },
        "theme": {
            "fonts": [{"key": key, "label": label} for key, (label, _) in FONTS.items()],
            "spacing": _options((("compact", "Щільно"), ("regular", "Звичайно"),
                                 ("airy", "Просторо"))),
            "radius": _options((("sharp", "Гострі"), ("soft", "М'які"), ("round", "Округлі"))),
            "container": _options((("narrow", "Вузький"), ("regular", "Звичайний"),
                                   ("wide", "Широкий"))),
        },
        "components": {
            "button": _options((("pill", "Пігулка"), ("rounded", "Заокруглена"),
                                ("square", "Прямокутна"))),
            "card": _options((("flat", "Пласка"), ("outline", "З контуром"),
                              ("raised", "З тінню"), ("glass", "Скло"))),
            "header": _options((("sticky", "Закріплена"), ("static", "Звичайна"))),
            "footer": _options((("simple", "Проста"), ("detailed", "Детальна"))),
        },
        "responsive": {
            "mobile_menu": _options((("drawer", "Висувне меню"), ("inline", "Рядок посилань"))),
            "mobile_columns": [{"key": 1, "label": "1"}, {"key": 2, "label": "2"}],
        },
        "actions": _options(sections.ACTION_KINDS),
        "social_platforms": list(spec.SOCIAL_PLATFORMS),
        "icons": [{"key": key, "label": sections.ICON_LABELS[key], "svg": str(icons.icon(key))}
                  for key in sections.ICONS],
        "designs": [design.describe() for design in DESIGNS.values()],
        "templates": [template.describe() for template in TEMPLATES.values()],
        "limits": {"sections": LIMITS["sections"], "body_bytes": LIMITS["body_bytes"],
                   "assets": files.MAX_ASSETS, "max_dimension": files.MAX_DIMENSION,
                   "image_types": sorted(set(files.MIME_EXTENSION)),
                   "upload_mb": max_upload_mb},
    }
