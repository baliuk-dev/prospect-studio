"""Demo Studio 2.0 routes (stage 3): the template library inside the app.

    GET  /api/demo-studio/library/templates          templates a new demo can be made from
    POST /api/demo-studio/library/demos              a new format-2 demo from a template version
    GET  /api/demo-studio/demos/{id}/editor-catalog  the editor catalog of a format-2 demo
    GET  /demo-studio/library/{kind}/{id}/{version}/{path}
                                                     one library file for preview / editor / /p/

Library files are read only through template_library.serve.ResourceReader: ids, version and
path are checked, the package must be usable (valid, compatible, unchanged since release),
the file must be listed in its manifest with a servable role and is re-hashed; any failure
is the same plain 404. Old demos never use these routes.
"""
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError
from app.database.session import get_db
from app.models import Business, DemoSite
from app.schemas.demo_studio import DemoRow
from app.services.crm.common import get_lead
from app.services.demo_studio import service
from app.services.demo_studio2 import editor2, library, service2, smart
from app.services.demo_studio2.dispatch import is_v2
from app.services.template_library.errors import LibraryError
from app.services.template_library.snapshot import TemplateRef

router = APIRouter(prefix="/demo-studio", tags=["demo-studio-library"])
files_router = APIRouter(include_in_schema=False)
NOT_FOUND = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
             "Content-Security-Policy": "default-src 'none'; sandbox"}


class LibraryDemoIn(BaseModel):
    business_id: int = Field(ge=1)
    template: str = Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")
    version: Optional[str] = Field(default=None, pattern=r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
    palette: Optional[str] = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,29}$")
    title: Optional[str] = Field(default=None, max_length=200)


@router.get("/library/templates")
def library_templates() -> dict:
    """Released, usable templates of the library (the newest version of each)."""
    return {"items": service2.catalog_rows()}


@router.post("/library/demos", response_model=DemoRow, status_code=201)
def create_library_demo(data: LibraryDemoIn, db: Session = Depends(get_db)) -> DemoRow:
    service.ensure_schema(db)
    demo = service2.create_demo(db, business_id=data.business_id, template=data.template,
                                version=data.version, palette=data.palette, title=data.title)
    return service.demo_row(demo, db.get(Business, demo.business_id))


class SmartDemoIn(BaseModel):
    business_id: int = Field(ge=1)
    template: Optional[str] = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,39}$")   # manual choice
    confirm_new: bool = False      # the lead already has demos: the person confirmed one more
    title: Optional[str] = Field(default=None, max_length=200)


@router.get("/library/recommendation")
def library_recommendation(business_id: int, db: Session = Depends(get_db)) -> dict:
    """Stage 7: which template fits the lead and why (template None = pick by hand)."""
    service.ensure_schema(db)
    result = smart.for_lead(db, get_lead(db, business_id))
    result["demos_total"] = db.query(DemoSite).filter(DemoSite.business_id == business_id).count()
    return result


@router.post("/library/smart-demos", status_code=201)
def create_smart_demo(data: SmartDemoIn, db: Session = Depends(get_db)) -> dict:
    """Stage 7: one click — template -> the lead's data -> a new demo ready for the preview."""
    service.ensure_schema(db)
    demo, choice = smart.create(db, business_id=data.business_id, template=data.template,
                               confirm_new=data.confirm_new, title=data.title)
    row = service.demo_row(demo, db.get(Business, demo.business_id))
    return {"demo": row.model_dump(mode="json"), "choice": {k: choice.get(k) for k in ("template", "rule", "reason")},
            "missing": demo.site_spec["autofill"]["missing"]}


@router.get("/demos/{demo_id}/editor-catalog")
def editor_catalog(demo_id: int, db: Session = Depends(get_db)) -> dict:
    demo = service.get_demo(db, demo_id)
    if not is_v2(demo.site_spec):
        raise ConflictError("Це демо старого формату: його редактор бере звичайний каталог",
                            code="not_library_demo")
    lib = demo.site_spec["library"]
    snapshot = service2.snapshot_for(TemplateRef(lib["template"], lib["version"], lib["package_hash"]))
    return editor2.catalog(snapshot, get_settings().demo_max_upload_mb)


@files_router.get("/demo-studio/library/{kind}/{package_id}/{version}/{rel:path}")
def library_file(kind: str, package_id: str, version: str, rel: str):
    try:
        served = library.reader().read(kind, package_id, version, rel)
    except LibraryError:
        return PlainTextResponse("not found", status_code=404, headers=NOT_FOUND)
    return Response(served.data, media_type=served.mime, headers=served.headers)
