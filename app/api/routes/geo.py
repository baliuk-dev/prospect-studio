import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.geo import (
    GeoImportReport,
    GeoNode,
    GeoPlaceDetail,
    GeoPlaceSearchResponse,
    GeoStats,
)
from app.services.geo import queries
from app.services.geo.importer import analyze_file, apply_import, sha256_of
from app.services.geo.reports import build_report
from app.services.geo.uploads import save_upload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/geo", tags=["geography"])


@router.get("/stats", response_model=GeoStats)
def stats(db: Session = Depends(get_db)) -> GeoStats:
    return queries.get_stats(db)


@router.get("/children", response_model=list[GeoNode])
def children(
    parent_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> list[GeoNode]:
    """Direct children of an object; without parent_id returns the first level."""
    return queries.list_children(db, parent_id)


@router.get("/places", response_model=GeoPlaceSearchResponse)
def search_places(
    q: Optional[str] = Query(default=None, max_length=100),
    scope_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> GeoPlaceSearchResponse:
    return queries.search_places(db, q=q, scope_id=scope_id, limit=limit, offset=offset)


@router.get("/places/{place_id}", response_model=GeoPlaceDetail)
def place_detail(place_id: int, db: Session = Depends(get_db)) -> GeoPlaceDetail:
    return queries.get_place_detail(db, place_id)


@router.post("/import", response_model=GeoImportReport)
def import_katottg(
    file: UploadFile = File(...),
    label: Optional[str] = Form(default=None),
    dry_run: bool = Form(default=False),
    force: bool = Form(default=False),
    db: Session = Depends(get_db),
) -> GeoImportReport:
    settings = get_settings()
    path, filename = save_upload(file, settings)
    try:
        parsed = analyze_file(path)
        if dry_run:
            return build_report(parsed, filename=filename, dry_run=True)
        run = apply_import(
            db,
            parsed,
            filename=filename,
            sha256=sha256_of(path),
            label=(label or "").strip()[:100] or None,
            force=force,
        )
        return build_report(parsed, filename=filename, dry_run=False, run=run)
    finally:
        path.unlink(missing_ok=True)

