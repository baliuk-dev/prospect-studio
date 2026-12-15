"""Safe handling of an uploaded KATOTTG file (size limit, temp file)."""
import os
import tempfile
from pathlib import Path

from fastapi import UploadFile

from app.core.config import Settings
from app.core.errors import AppError, ValidationAppError
from app.services.geo.reader import SUPPORTED_SUFFIXES

CHUNK_SIZE = 1024 * 1024


def save_upload(upload: UploadFile, settings: Settings) -> tuple[Path, str]:
    """Save an upload to a temporary file. Returns (path, original file name).

    The caller must delete the file when finished.
    """
    filename = Path(upload.filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValidationAppError(
            "Підтримуються лише файли .xlsx та .csv", code="invalid_file"
        )

    target_dir = settings.uploads_dir / "geo"
    target_dir.mkdir(parents=True, exist_ok=True)
    max_bytes = settings.geo_max_upload_mb * 1024 * 1024

    handle, temp_name = tempfile.mkstemp(suffix=suffix, dir=target_dir)
    path = Path(temp_name)
    written = 0
    try:
        with os.fdopen(handle, "wb") as out:
            while True:
                chunk = upload.file.read(CHUNK_SIZE)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise AppError(
                        f"Файл завеликий (ліміт {settings.geo_max_upload_mb} МБ)",
                        code="file_too_large",
                        status_code=413,
                    )
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise

    if written == 0:
        path.unlink(missing_ok=True)
        raise ValidationAppError("Файл порожній", code="invalid_file")
    return path, filename

