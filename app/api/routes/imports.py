"""Lead import API (stage 11.2): upload -> preview -> apply -> report."""
from fastapi import APIRouter, Depends, File, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.automation import ImportOut, ImportPreview, ImportReport, ImportRequest
from app.services.imports import service as imports

router = APIRouter(prefix="/imports", tags=["imports"])


@router.get("", response_model=list[ImportOut])
def list_imports(db: Session = Depends(get_db)) -> list[ImportOut]:
    return imports.list_batches(db)


@router.post("", response_model=ImportOut, status_code=201)
def upload_import(file: UploadFile = File(...), db: Session = Depends(get_db)) -> ImportOut:
    return imports.upload(db, file, get_settings())


@router.get("/{batch_id}", response_model=ImportReport)
def get_import(batch_id: int, db: Session = Depends(get_db)) -> ImportReport:
    return imports.report(db, batch_id)


@router.post("/{batch_id}/preview", response_model=ImportPreview)
def preview_import(batch_id: int, data: ImportRequest,
                   db: Session = Depends(get_db)) -> ImportPreview:
    return imports.preview(db, get_settings(), batch_id, data)


@router.post("/{batch_id}/apply", response_model=ImportReport)
def apply_import(batch_id: int, data: ImportRequest,
                 db: Session = Depends(get_db)) -> ImportReport:
    return imports.apply(db, get_settings(), batch_id, data)


@router.get("/{batch_id}/report.csv")
def import_report_csv(batch_id: int, db: Session = Depends(get_db)) -> Response:
    filename, content = imports.report_csv(db, batch_id)
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"',
                             "X-Content-Type-Options": "nosniff"})


@router.delete("/{batch_id}", status_code=204)
def delete_import(batch_id: int, db: Session = Depends(get_db)) -> Response:
    imports.delete_batch(db, get_settings(), batch_id)
    return Response(status_code=204)
