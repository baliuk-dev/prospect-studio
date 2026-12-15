"""Demo Studio API (stages 9-10): /api/demo-studio/...

Requests that carry a site_spec are read with a size limit (1 MB) and validated by the
spec schema before anything is rendered or stored. Previews are HTML for an isolated
iframe (sandbox without allow-same-origin, strict CSP with hashes of the built-in
scripts only); uploaded images are served with nosniff and a sandbox CSP.

Stage 10: version history (list, preview, restore), client links (/share) and the ZIP
export of the saved demo.
"""
import json
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.core.config import get_settings
from app.core.errors import AppError, ValidationAppError
from app.database.session import get_db
from app.models import Business, Category
from app.schemas.demo_studio import (
    AddSectionIn,
    AssetOut,
    BusinessDataOut,
    DemoCreate,
    DemoDetail,
    DemoList,
    DemoRow,
    DemoUpdate,
    DuplicateIn,
    GenerateIn,
    GenerateOut,
    PreviewIn,
    PreviewOut,
    RestoreIn,
    RestoreOut,
    RestyleIn,
    SaveOut,
    ShareOut,
    SpecOut,
    SpecSave,
    TemplatesOut,
    VersionList,
)
from app.services.crm.common import get_lead
from app.services.demo_studio import service, sharing
from app.services.demo_studio.designs import DESIGNS
from app.services.demo_studio.export import ZIP_MEDIA_TYPE, build_zip
from app.services.demo_studio.generator import new_section, restyle
from app.services.demo_studio.recipes import TEMPLATES, suggest_for
from app.services.demo_studio.sections import LIMITS
from app.services.demo_studio.spec import DESIGN_KEYS, TEMPLATE_KEYS, spec_json
from app.services.exports.files import export_slot, remove_quietly
from app.services.demo_studio2.dispatch import is_v2

router = APIRouter(prefix="/demo-studio", tags=["demo-studio"])

_ORIGIN = re.compile(r"^https?://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?$")
_KEYS = lambda keys: "^(" + "|".join(keys) + ")$"  # noqa: E731
PREVIEW_SANDBOX = "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox"
PAGE_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "SAMEORIGIN", "Cache-Control": "no-store"}
FILE_HEADERS = {"X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "Cache-Control": "private, max-age=86400",
                "Cross-Origin-Resource-Policy": "cross-origin"}


def request_origin(request: Request) -> Optional[str]:
    """The app origin for image URLs in the preview. A Host header that is not a plain
    host[:port] is not trusted (it would end up in the CSP)."""
    origin = f"{request.url.scheme}://{request.url.netloc}"
    return origin if _ORIGIN.match(origin) else None


async def json_body(request: Request) -> Any:
    """The request body as JSON, at most LIMITS["body_bytes"] (413 otherwise)."""
    limit = LIMITS["body_bytes"]
    declared = request.headers.get("content-length", "")
    too_large = AppError(f"Запит завеликий (максимум {limit // 1000} КБ)",
                         code="payload_too_large", status_code=413)
    if declared.isdigit() and int(declared) > limit:
        raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise too_large
    try:
        return json.loads(body.decode("utf-8")) if body else {}
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationAppError("Тіло запиту не є коректним JSON", code="invalid_json") from exc


def parse(model: type[BaseModel], payload: Any):
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        raise ValidationAppError("Помилка валідації запиту", details=jsonable_encoder(
            exc.errors(include_url=False, include_context=False))) from exc


# ---------- catalog ----------

@router.get("/catalog")
def read_catalog() -> dict:
    """Section types with their fields, settings, animations, icons, designs, templates."""
    return service.catalog(get_settings().demo_max_upload_mb)


@router.get("/designs")
def list_designs() -> list[dict]:
    return [design.describe() for design in DESIGNS.values()]


@router.get("/templates", response_model=TemplatesOut)
def list_templates(business_id: Optional[int] = Query(default=None, ge=1),
                   db: Session = Depends(get_db)) -> TemplatesOut:
    """Category templates; with business_id also the template suggested for its category."""
    suggested, category = None, None
    if business_id:
        business = get_lead(db, business_id)
        record = db.get(Category, business.category_id) if business.category_id else None
        category = record.name_uk if record is not None else None
        suggested = suggest_for(record.slug if record is not None else None, category,
                                business.name)
    return TemplatesOut(items=[t.describe() for t in TEMPLATES.values()],
                        suggested=suggested, business_category=category)


@router.post("/generate", response_model=GenerateOut)
def generate_spec(data: GenerateIn, db: Session = Depends(get_db)) -> GenerateOut:
    """The initial site_spec for a business, without saving (preview of a generation)."""
    return service.generate(db, business_id=data.business_id, template=data.template,
                            design=data.design, palette=data.palette)


# ---------- demos ----------

@router.get("/demos", response_model=DemoList)
def list_demos(
    q: Optional[str] = Query(default=None, max_length=100),
    business_id: Optional[int] = Query(default=None, ge=1),
    design: Optional[str] = Query(default=None, pattern=_KEYS(DESIGN_KEYS)),
    template: Optional[str] = Query(default=None, pattern=_KEYS(TEMPLATE_KEYS)),
    sort: str = Query(default="updated", pattern=_KEYS(service.SORTS)),
    direction: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> DemoList:
    return service.list_demos(db, q=q, business_id=business_id, design=design,
                              template=template, sort=sort, direction=direction,
                              limit=limit, offset=offset)


def demo_business(db: Session, demo) -> Optional[Business]:
    return db.get(Business, demo.business_id)


@router.post("/demos", response_model=list[DemoRow], status_code=201)
def create_demos(data: DemoCreate, db: Session = Depends(get_db)) -> list[DemoRow]:
    """Create a demo for a business (or one per design with `designs`)."""
    demos = service.create_demos(db, data)
    return [service.demo_row(demo, demo_business(db, demo)) for demo in demos]


@router.get("/demos/{demo_id}", response_model=DemoDetail)
def read_demo(demo_id: int, db: Session = Depends(get_db)) -> DemoDetail:
    return service.demo_detail(db, service.get_demo(db, demo_id))


@router.patch("/demos/{demo_id}", response_model=DemoRow)
def update_demo(demo_id: int, data: DemoUpdate, db: Session = Depends(get_db)) -> DemoRow:
    demo = service.rename_demo(db, service.get_demo(db, demo_id), data.title)
    return service.demo_row(demo, demo_business(db, demo))


@router.delete("/demos/{demo_id}")
def delete_demo(demo_id: int, confirm: bool = Query(default=False),
                db: Session = Depends(get_db)) -> dict:
    """Delete a demo, its versions and images. Requires ?confirm=true."""
    service.delete_demo(db, get_settings(), service.get_demo(db, demo_id), confirm=confirm)
    return {"deleted": demo_id}


@router.put("/demos/{demo_id}/spec", response_model=SaveOut)
def save_spec(demo_id: int, payload: Any = Depends(json_body),
              db: Session = Depends(get_db)) -> SaveOut:
    """Save the working spec. `revision` must be the current one (409 stale_revision)."""
    data = parse(SpecSave, payload)
    demo, spec = service.save_spec(db, service.get_demo(db, demo_id), data.spec,
                                   data.revision, get_settings())
    assets = len(service.demo_assets(db, demo.id))
    return SaveOut(demo=service.demo_row(demo, demo_business(db, demo), assets), spec=spec)


@router.post("/demos/{demo_id}/duplicate", response_model=DemoRow, status_code=201)
def duplicate_demo(demo_id: int, data: Optional[DuplicateIn] = None,
                   db: Session = Depends(get_db)) -> DemoRow:
    clone = service.duplicate_demo(db, get_settings(), service.get_demo(db, demo_id),
                                   data.title if data else None)
    assets = len(service.demo_assets(db, clone.id))
    return service.demo_row(clone, demo_business(db, clone), assets)


@router.get("/demos/{demo_id}/business", response_model=BusinessDataOut)
def business_data(demo_id: int, db: Session = Depends(get_db)) -> BusinessDataOut:
    """Current data of the demo's business from the CRM (the editor may copy it in)."""
    return service.business_data(db, service.get_demo(db, demo_id).business_id)


# ---------- preview ----------

@router.post("/demos/{demo_id}/preview", response_model=PreviewOut)
def preview_spec(demo_id: int, request: Request, payload: Any = Depends(json_body),
                 db: Session = Depends(get_db)) -> PreviewOut:
    """HTML of the posted (unsaved) spec for the editor's iframe srcdoc."""
    data = parse(PreviewIn, payload)
    preview = service.render_preview(db, service.get_demo(db, demo_id), data.spec,
                                     origin=request_origin(request), settle=data.settle,
                                     mode=data.mode, editable=data.editable)
    return PreviewOut(html=preview.result.html, sections=preview.result.sections,
                      skipped=preview.result.skipped)


@router.get("/demos/{demo_id}/preview", response_class=HTMLResponse)
def preview_page(demo_id: int, request: Request, db: Session = Depends(get_db)):
    """The saved demo as a clean page (open in a new tab): what a client would see, without
    the editor's "Додайте…" hints. Sandboxed: an opaque origin, no access to the app; only
    the renderer's own scripts may run."""
    preview = service.render_preview(db, service.get_demo(db, demo_id),
                                     origin=request_origin(request), mode="public")
    return sandboxed_page(preview.result)


def sandboxed_page(result) -> HTMLResponse:
    return HTMLResponse(result.html, headers={
        **PAGE_HEADERS, "Content-Security-Policy": f"{result.csp}; {PREVIEW_SANDBOX}"})


# ---------- version history ----------

@router.get("/demos/{demo_id}/versions", response_model=VersionList)
def list_versions(demo_id: int, db: Session = Depends(get_db)) -> VersionList:
    """Saved versions, newest first (at most DEMO_MAX_VERSIONS are kept)."""
    demo = service.get_demo(db, demo_id)
    return VersionList(items=service.list_versions(db, demo),
                       limit=get_settings().demo_max_versions, revision=demo.revision)


@router.get("/demos/{demo_id}/versions/{version_no}/preview", response_class=HTMLResponse)
def version_preview(demo_id: int, version_no: int, request: Request,
                    db: Session = Depends(get_db)):
    """A saved version as a clean page (read-only; nothing changes until a restore)."""
    demo = service.get_demo(db, demo_id)
    version = service.get_version(db, demo, version_no)
    preview = service.render_preview(db, demo, version.site_spec,
                                     origin=request_origin(request), mode="public")
    return sandboxed_page(preview.result)


@router.post("/demos/{demo_id}/versions/{version_no}/restore", response_model=RestoreOut)
def restore_version(demo_id: int, version_no: int, data: RestoreIn,
                    db: Session = Depends(get_db)) -> RestoreOut:
    """Make the version the working state (a new version "Відновлено версію N" is added;
    the history stays). `revision` must be the editor's current one (409 otherwise)."""
    demo, spec, changed = service.restore_version(db, service.get_demo(db, demo_id),
                                                  version_no, data.revision, get_settings())
    assets = len(service.demo_assets(db, demo.id))
    return RestoreOut(demo=service.demo_row(demo, demo_business(db, demo), assets),
                      spec=spec, changed=changed, versions=service.list_versions(db, demo))


# ---------- client link ----------

@router.get("/demos/{demo_id}/share", response_model=ShareOut)
def read_share(demo_id: int, request: Request, db: Session = Depends(get_db)) -> ShareOut:
    demo = service.get_demo(db, demo_id)
    return sharing.share_out(demo, get_settings(), request_origin(request))


@router.post("/demos/{demo_id}/share", response_model=ShareOut)
def create_share(demo_id: int, request: Request, db: Session = Depends(get_db)) -> ShareOut:
    """Turn the client link on (an active link stays the same)."""
    demo = sharing.create_link(db, service.get_demo(db, demo_id))
    return sharing.share_out(demo, get_settings(), request_origin(request))


@router.post("/demos/{demo_id}/share/rotate", response_model=ShareOut)
def rotate_share(demo_id: int, request: Request, db: Session = Depends(get_db)) -> ShareOut:
    """A new link; the old one stops working at once."""
    demo = sharing.rotate_link(db, service.get_demo(db, demo_id))
    return sharing.share_out(demo, get_settings(), request_origin(request))


@router.delete("/demos/{demo_id}/share", response_model=ShareOut)
def delete_share(demo_id: int, request: Request, db: Session = Depends(get_db)) -> ShareOut:
    demo = sharing.disable_link(db, service.get_demo(db, demo_id))
    return sharing.share_out(demo, get_settings(), request_origin(request))


# ---------- ZIP export ----------

@router.get("/demos/{demo_id}/export", response_class=FileResponse,
            responses={200: {"content": {ZIP_MEDIA_TYPE: {}}}})
def export_demo(demo_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """The saved demo as a static site in a ZIP (index.html, assets/, README.md)."""
    demo = service.get_demo(db, demo_id)
    with export_slot():
        export = build_zip(db, get_settings(), demo)
    return FileResponse(export.path, media_type=ZIP_MEDIA_TYPE, filename=export.filename,
                        background=BackgroundTask(remove_quietly, export.path),
                        headers={"Cache-Control": "no-store",
                                 "X-Export-Images": str(export.images)})


# ---------- spec transformations (nothing is saved) ----------

@router.post("/spec/sections", response_model=SpecOut)
def add_section(payload: Any = Depends(json_body)) -> SpecOut:
    """Add a section of a type to the posted spec (defaults of the design and template)."""
    data = parse(AddSectionIn, payload)
    if is_v2(data.spec):         # Demo Studio 2.0: only the template's optional slots
        from app.services.demo_studio2 import editor2, service2
        from app.services.template_library.snapshot import TemplateRef
        service.parse_spec(data.spec)
        lib = data.spec["library"]
        snapshot = service2.snapshot_for(TemplateRef(lib["template"], lib["version"], lib["package_hash"]))
        try:
            spec_data, section_id = editor2.add_section(snapshot, data.spec, data.type)
        except ValueError as exc:
            raise ValidationAppError(str(exc), code="invalid_section") from exc
        return SpecOut(spec=spec_data, section_id=section_id)
    spec = service.parse_spec(data.spec)
    try:
        spec, section_id = new_section(spec, data.type, after=data.after, title=data.title)
    except ValueError as exc:
        raise ValidationAppError(str(exc), code="invalid_section") from exc
    return SpecOut(spec=spec_json(spec), section_id=section_id)


@router.post("/spec/design", response_model=SpecOut)
def change_design(payload: Any = Depends(json_body)) -> SpecOut:
    """Switch the design system of the posted spec: content and section order stay."""
    data = parse(RestyleIn, payload)
    if is_v2(data.spec):         # Demo Studio 2.0: a demo is pinned to its template version
        raise ValidationAppError("Демо з бібліотеки шаблонів не змінює дизайн-систему: для іншого "
                                 "шаблону створіть нове демо", code="template_pinned")
    service.check_palette(data.design, data.palette)
    return SpecOut(spec=spec_json(restyle(service.parse_spec(data.spec), data.design,
                                          data.palette)))


# ---------- images ----------

@router.get("/demos/{demo_id}/assets", response_model=list[AssetOut])
def list_assets(demo_id: int, db: Session = Depends(get_db)) -> list[AssetOut]:
    demo = service.get_demo(db, demo_id)
    return [service.asset_out(asset) for asset in service.demo_assets(db, demo.id)]


@router.post("/demos/{demo_id}/assets", response_model=AssetOut, status_code=201)
def upload_asset(demo_id: int, file: UploadFile = File(...),
                 db: Session = Depends(get_db)) -> AssetOut:
    """Upload an image (PNG / JPEG / WebP / GIF, DEMO_MAX_UPLOAD_MB)."""
    demo = service.get_demo(db, demo_id)
    return service.asset_out(service.upload_asset(db, get_settings(), demo, file))


@router.delete("/demos/{demo_id}/assets/{asset_id}")
def delete_asset(demo_id: int, asset_id: int, db: Session = Depends(get_db)) -> dict:
    """Remove a photo. One still needed by a saved version is only hidden from the list
    ("hidden": true) and stays for previews and restores of that version."""
    removed = service.delete_asset(db, get_settings(), service.get_demo(db, demo_id),
                                   asset_id)
    return {"deleted": asset_id, "hidden": not removed}


@router.get("/demos/{demo_id}/assets/{asset_id}/file")
def asset_file(demo_id: int, asset_id: int, db: Session = Depends(get_db)):
    asset = service.get_asset(db, service.get_demo(db, demo_id), asset_id)
    path = service.asset_path(get_settings(), asset)
    return FileResponse(path, media_type=asset.mime, headers=FILE_HEADERS,
                        content_disposition_type="inline")
