"""Backups API (stage 11.1): Settings → «Резервні копії»."""
from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationAppError
from app.database.session import get_db
from app.models import Job
from app.models.job import JobStatus, JobType
from app.schemas.backups import (
    BackupCheck,
    BackupCreate,
    BackupList,
    BackupOut,
    MaintenanceStatus,
    RestoreOut,
    RestoreRequest,
)
from app.services.backups import service
from app.services.backups.archive import BackupInfo
from app.services.backups.maintenance import state as maintenance
from app.services.system import migration_state

router = APIRouter(prefix="/backups", tags=["backups"])


def backup_out(item: BackupInfo) -> BackupOut:
    manifest = item.manifest or {}
    uploads = manifest.get("uploads") or {}
    counts = manifest.get("counts") if isinstance(manifest.get("counts"), dict) else {}
    return BackupOut(
        name=item.name, kind=item.kind, kind_label=item.kind_label, size=item.size,
        created_at=item.created_at, app_version=manifest.get("app_version"),
        alembic_revision=manifest.get("alembic_revision"),
        counts={k: int(v) for k, v in counts.items() if isinstance(v, int)},
        uploads_included=bool(uploads.get("included")), uploads_files=int(uploads.get("files") or 0),
        note=manifest.get("note") or None,
    )


@router.get("", response_model=BackupList)
def list_backups(request: Request, db: Session = Depends(get_db)) -> BackupList:
    settings = get_settings()
    items = service.list_backups(settings)
    scheduler = getattr(request.app.state, "backup_scheduler", None)
    _, current = migration_state(db)
    try:
        _, head = service.revisions()
    except Exception:  # noqa: BLE001
        head = None
    return BackupList(
        items=[backup_out(i) for i in items], directory=str(settings.backups_dir),
        total_size=sum(i.size for i in items), auto=settings.backup_auto,
        interval_hours=settings.backup_interval_hours, keep=service.keep_limits(settings),
        include_uploads=settings.backup_include_uploads,
        before_migration=settings.backup_before_migration,
        last_auto_error=scheduler.last_error if scheduler else None,
        current_revision=current, head_revision=head,
    )


@router.post("", response_model=BackupOut, status_code=201)
def create_backup(data: BackupCreate) -> BackupOut:
    return backup_out(service.create(get_settings(), "manual",
                                     include_uploads=data.include_uploads, note=data.note))


@router.get("/status", response_model=MaintenanceStatus)
def status() -> MaintenanceStatus:
    return MaintenanceStatus(maintenance=maintenance.active, reason=maintenance.reason)


@router.post("/upload", response_model=BackupOut, status_code=201)
def upload_backup(file: UploadFile = File(...)) -> BackupOut:
    if not (file.filename or "").lower().endswith(".zip"):
        raise ValidationAppError("Обери ZIP-файл резервної копії PROSPECT STUDIO")
    return backup_out(service.save_upload(get_settings(), file.file))


@router.get("/{name}/download")
def download_backup(name: str) -> FileResponse:
    item = service.get(get_settings(), name)
    return FileResponse(item.path, media_type="application/zip", filename=item.name)


@router.get("/{name}/check", response_model=BackupCheck)
def check_backup(name: str) -> BackupCheck:
    manifest = service.check(get_settings(), name)
    uploads = manifest.get("uploads") or {}
    return BackupCheck(name=name, alembic_revision=manifest.get("alembic_revision"),
                       needs_upgrade=bool(manifest.get("needs_upgrade")),
                       counts=manifest.get("counts") or {},
                       uploads_included=bool(uploads.get("included")),
                       app_version=manifest.get("app_version"))


@router.delete("/{name}", status_code=204)
def delete_backup(name: str) -> Response:
    service.delete(get_settings(), name)
    return Response(status_code=204)


@router.post("/{name}/restore", response_model=RestoreOut)
def restore_backup(name: str, data: RestoreRequest, request: Request) -> RestoreOut:
    if data.confirm.strip().upper() != service.CONFIRM_WORD:
        raise ValidationAppError(f"Для підтвердження введи слово {service.CONFIRM_WORD}")
    services = request.app.state.services

    def busy_jobs() -> int:
        from app.database.session import get_session_factory

        with get_session_factory()() as db:
            return db.scalar(select(func.count(Job.id)).where(
                Job.type.in_((JobType.DISCOVERY, JobType.VERIFICATION)),
                Job.status.in_((JobStatus.RUNNING, JobStatus.CANCELLING)))) or 0

    result = service.restore(get_settings(), name, stop_services=services.stop,
                             start_services=services.start, busy_jobs=busy_jobs)
    return RestoreOut(restored=backup_out(result.restored),
                      pre_restore=backup_out(result.pre_restore), upgraded=result.upgraded,
                      uploads_restored=result.uploads_restored,
                      from_revision=result.from_revision)
