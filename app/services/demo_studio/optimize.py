"""Optional optimisation of uploaded demo photos (Stage 11.5).

Phone photos are often 4000+ px and several megabytes, which makes demo pages slow.
When Pillow is installed (requirements.txt) and DEMO_OPTIMIZE_PHOTOS is on, an upload that
already passed every check in assets.check_image is:
  * turned upright by its EXIF orientation (the stored copy then needs no EXIF);
  * scaled down so the longer side is at most DEMO_PHOTO_MAX_PX;
  * re-encoded in the same format (JPEG quality 85 progressive, PNG optimize, WebP 85).
The new bytes are kept only when the photo was rotated/scaled or the result is smaller;
otherwise the original is stored unchanged. GIF (animation) and animated WebP are never
touched. Without Pillow, or on any decoding error, this is a no-op: the validated original
is stored exactly as before Stage 11.5.
"""
import io
import logging
from dataclasses import replace

from app.core.config import Settings
from app.services.demo_studio.assets import CheckedImage

logger = logging.getLogger(__name__)

_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
_ORIENTATION = 0x0112


def pillow_available() -> bool:
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def _encode(image, fmt: str) -> bytes:
    out = io.BytesIO()
    if fmt == "JPEG":
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        image.save(out, "JPEG", quality=85, optimize=True, progressive=True)
    elif fmt == "PNG":
        image.save(out, "PNG", optimize=True)
    else:
        image.save(out, "WEBP", quality=85, method=4)
    return out.getvalue()


def optimize_image(data: bytes, checked: CheckedImage, *, max_px: int,
                   enabled: bool = True) -> tuple[bytes, CheckedImage]:
    """(bytes to store, their CheckedImage). Never raises: the original on any problem."""
    fmt = _FORMATS.get(checked.mime)
    if not enabled or fmt is None:
        return data, checked
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return data, checked
    try:
        with Image.open(io.BytesIO(data)) as source:
            if getattr(source, "is_animated", False):
                return data, checked
            orientation = source.getexif().get(_ORIENTATION, 1)
            rotate = orientation not in (None, 1)
            resize = max(source.size) > max_px
            image = ImageOps.exif_transpose(source) if rotate else source
            if resize:
                image = image.copy() if image is source else image
                image.thumbnail((max_px, max_px), Image.LANCZOS)
            encoded = _encode(image, fmt)
            width, height = image.size
    except Exception as error:  # a file Pillow cannot decode stays as uploaded
        logger.warning("Photo optimisation skipped: %s", error)
        return data, checked
    if not (rotate or resize) and len(encoded) >= len(data):
        return data, checked
    return encoded, replace(checked, width=width, height=height, size=len(encoded))


def optimize_upload(data: bytes, checked: CheckedImage,
                    settings: Settings) -> tuple[bytes, CheckedImage]:
    return optimize_image(data, checked, max_px=settings.demo_photo_max_px,
                          enabled=settings.demo_optimize_photos)

