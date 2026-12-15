"""Uploaded images of a demo: validation, storage and safe paths.

Only PNG, JPEG, WebP and GIF (no SVG: it can carry scripts). An upload passes when the
extension, the declared MIME type and the file content (magic bytes) agree, the size is
within DEMO_MAX_UPLOAD_MB and the dimensions can be read (<= MAX_DIMENSION px).
The file is stored as storage/uploads/{demo_id}/{random token}.{ext}: the original name
is a label only and never part of a path. Files are served with nosniff and a sandbox
CSP (see the API), so an upload can never run as a page or a script.
"""
import os
import re
import secrets
import shutil
import struct
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Optional

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationAppError

EXTENSIONS = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
              "webp": "image/webp", "gif": "image/gif"}
MIME_EXTENSION = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
                  "image/gif": "gif"}
# Declared types that say nothing (some clients send them); the content still decides.
NEUTRAL_TYPES = {"", "application/octet-stream"}
MAX_DIMENSION = 8000
MAX_ASSETS = 60
CHUNK_SIZE = 256 * 1024
STORED_NAME = re.compile(r"^[a-f0-9]{32}\.(png|jpg|webp|gif)$")
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


@dataclass(frozen=True)
class CheckedImage:
    mime: str
    extension: str
    width: int
    height: int
    size: int


def sniff(data: bytes) -> Optional[str]:
    """The image type by content, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


def _jpeg_size(data: bytes) -> Optional[tuple[int, int]]:
    i, end = 2, len(data)
    while i + 4 <= end:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:          # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker in (0xD9, 0xDA):  # end of image / start of scan before a frame header
            return None
        (length,) = struct.unpack(">H", data[i + 2:i + 4])
        if length < 2:
            return None
        if marker in _SOF:
            if i + 9 > end:
                return None
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            return width, height
        i += 2 + length
    return None


def _webp_size(data: bytes) -> Optional[tuple[int, int]]:
    chunk = data[12:16]
    if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
        b0, b1, b2, b3 = data[21:25]
        width = 1 + (b0 | ((b1 & 0x3F) << 8))
        height = 1 + ((b1 >> 6) | (b2 << 2) | ((b3 & 0x0F) << 10))
        return width, height
    if chunk == b"VP8X" and len(data) >= 30:
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
        return width, height
    return None


def dimensions(data: bytes, mime: str) -> Optional[tuple[int, int]]:
    """(width, height) read from the file header, or None when it cannot be read."""
    if mime == "image/png":
        if len(data) >= 24 and data[12:16] == b"IHDR":
            return struct.unpack(">II", data[16:24])
        return None
    if mime == "image/gif":
        return struct.unpack("<HH", data[6:10]) if len(data) >= 10 else None
    if mime == "image/webp":
        return _webp_size(data)
    if mime == "image/jpeg":
        return _jpeg_size(data)
    return None


def clean_original_name(name: Optional[str]) -> str:
    """A display label: the last path part, no control characters, at most 255 chars."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = "".join(ch for ch in unicodedata.normalize("NFC", base)
                   if unicodedata.category(ch)[0] != "C").strip()
    return (base or "image")[:255]


def check_image(data: bytes, *, filename: Optional[str], declared: Optional[str],
                max_bytes: int) -> CheckedImage:
    """Validate an upload (all checks, nothing written). ValidationAppError / 413."""
    if not data:
        raise ValidationAppError("Файл порожній", code="invalid_file")
    if len(data) > max_bytes:
        raise AppError(f"Файл завеликий (ліміт {max_bytes // (1024 * 1024)} МБ)",
                       code="file_too_large", status_code=413)
    suffix = clean_original_name(filename).rsplit(".", 1)
    extension = suffix[1].lower() if len(suffix) == 2 else ""
    if extension not in EXTENSIONS:
        raise ValidationAppError("Дозволені лише зображення PNG, JPEG, WebP або GIF",
                                 code="invalid_file_type")
    declared_type = (declared or "").split(";")[0].strip().lower()
    if declared_type not in NEUTRAL_TYPES and declared_type not in MIME_EXTENSION:
        raise ValidationAppError("Дозволені лише зображення PNG, JPEG, WebP або GIF",
                                 code="invalid_file_type")
    actual = sniff(data)
    if actual is None:
        raise ValidationAppError("Вміст файлу не є зображенням PNG, JPEG, WebP або GIF",
                                 code="invalid_file_content")
    if EXTENSIONS[extension] != actual or (declared_type not in NEUTRAL_TYPES
                                           and declared_type != actual):
        raise ValidationAppError("Розширення або тип файлу не збігаються з його вмістом",
                                 code="invalid_file_content")
    size = dimensions(data, actual)
    if not size or not all(size):
        raise ValidationAppError("Не вдалося прочитати розміри зображення: файл пошкоджений",
                                 code="invalid_file_content")
    width, height = size
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise ValidationAppError(
            f"Зображення завелике: {width}×{height} px (максимум {MAX_DIMENSION} px)",
            code="image_too_large")
    return CheckedImage(mime=actual, extension=MIME_EXTENSION[actual], width=width,
                        height=height, size=len(data))


def read_limited(stream: BinaryIO, max_bytes: int) -> bytes:
    """Read an upload, stopping (413) as soon as it exceeds the limit."""
    parts, total = [], 0
    while True:
        chunk = stream.read(CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AppError(f"Файл завеликий (ліміт {max_bytes // (1024 * 1024)} МБ)",
                           code="file_too_large", status_code=413)
        parts.append(chunk)
    return b"".join(parts)


# ---------- storage ----------

def demo_dir(settings: Settings, demo_id: int) -> Path:
    if not isinstance(demo_id, int) or isinstance(demo_id, bool) or demo_id < 1:
        raise ValueError("invalid demo id")
    return settings.uploads_dir / str(demo_id)


def stored_path(settings: Settings, demo_id: int, filename: str) -> Path:
    """The path of a stored file. Only generated names are accepted, and the result must
    stay inside the demo's folder (no traversal, no symlinks out)."""
    if not STORED_NAME.match(filename or ""):
        raise NotFoundError("Файл не знайдено")
    base = demo_dir(settings, demo_id).resolve()
    path = (base / filename).resolve()
    if path.parent != base:
        raise NotFoundError("Файл не знайдено")
    return path


def new_name(extension: str) -> str:
    return f"{secrets.token_hex(16)}.{extension}"


def write_file(settings: Settings, demo_id: int, data: bytes, extension: str) -> str:
    """Write bytes under a new random name (atomic: temp file + rename)."""
    folder = demo_dir(settings, demo_id)
    folder.mkdir(parents=True, exist_ok=True)
    name = new_name(extension)
    target = stored_path(settings, demo_id, name)
    handle, temp_name = tempfile.mkstemp(dir=folder, prefix=".upload-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(temp_name, target)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return name


def copy_file(settings: Settings, source_demo: int, filename: str, target_demo: int) -> str:
    source = stored_path(settings, source_demo, filename)
    if not source.is_file():
        raise NotFoundError("Файл фото не знайдено на диску")
    return write_file(settings, target_demo, source.read_bytes(), filename.rsplit(".", 1)[1])


def remove_file(settings: Settings, demo_id: int, filename: str) -> None:
    try:
        stored_path(settings, demo_id, filename).unlink(missing_ok=True)
    except NotFoundError:
        pass


def remove_demo_dir(settings: Settings, demo_id: int) -> None:
    folder = demo_dir(settings, demo_id)
    root = settings.uploads_dir.resolve()
    if folder.is_symlink():
        folder.unlink()
        return
    if folder.is_dir() and folder.resolve().parent == root:
        shutil.rmtree(folder, ignore_errors=True)
