"""Stage 11.5: optional optimisation of uploaded demo photos (Pillow).

Photos are turned upright by EXIF and scaled down to DEMO_PHOTO_MAX_PX; without Pillow,
when switched off, for GIFs or for files Pillow cannot decode the validated original is
stored unchanged. No network is used."""
import builtins
import io

import pytest

from app.core.config import get_settings
from app.services.demo_studio import assets as files
from app.services.demo_studio.optimize import optimize_image, pillow_available
from tests.demo_data import create_business, create_demo, gif, jpeg, upload

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


def photo(width, height, fmt="JPEG", orientation=None) -> bytes:
    image = Image.new("RGB", (width, height), (200, 120, 40))
    for x in range(0, width, 7):  # some detail, so JPEG is not trivially small
        image.putpixel((x, (x * 3) % height), (10, 10, 10))
    out = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        image.save(out, fmt, exif=exif.tobytes(), quality=95)
    else:
        image.save(out, fmt, **({"quality": 95} if fmt == "JPEG" else {}))
    return out.getvalue()


def checked(data, name="photo.jpg", mime="image/jpeg"):
    return files.check_image(data, filename=name, declared=mime, max_bytes=50 * 1024 * 1024)


def test_large_photo_is_scaled_down_and_turned_upright():
    data = photo(3000, 2000, orientation=6)       # rotated 90°: really 2000 × 3000
    info = checked(data)
    assert (info.width, info.height) == (3000, 2000)
    out, result = optimize_image(data, info, max_px=1920)
    assert (result.width, result.height) == (1280, 1920)
    assert result.size == len(out) and result.mime == "image/jpeg" and result.extension == "jpg"
    with Image.open(io.BytesIO(out)) as image:
        assert image.size == (1280, 1920)
        assert image.getexif().get(0x0112) in (None, 1)
    assert files.dimensions(out, "image/jpeg") == (1280, 1920)


def test_small_photo_is_kept_when_reencoding_does_not_help():
    data = photo(40, 30, fmt="PNG")
    optimized = io.BytesIO()
    Image.open(io.BytesIO(data)).save(optimized, "PNG", optimize=True)
    info = checked(data, "a.png", "image/png")
    out, result = optimize_image(data, info, max_px=1920)
    assert len(out) <= len(data)
    if len(optimized.getvalue()) >= len(data):
        assert out == data and result == info


@pytest.mark.parametrize("data,name,mime", [
    (gif(3000, 3000), "a.gif", "image/gif"),       # animation-capable: never touched
    (jpeg(3000, 2000), "a.jpg", "image/jpeg"),     # header only: Pillow cannot decode it
])
def test_gif_and_undecodable_files_stay_unchanged(data, name, mime):
    info = checked(data, name, mime)
    assert optimize_image(data, info, max_px=1920) == (data, info)


def test_disabled_or_without_pillow_is_a_no_op(monkeypatch):
    data = photo(2500, 1000)
    info = checked(data)
    assert optimize_image(data, info, max_px=1920, enabled=False) == (data, info)
    real_import = builtins.__import__

    def no_pil(name, *args, **kwargs):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError("no Pillow")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_pil)
    assert pillow_available() is False
    assert optimize_image(data, info, max_px=1920) == (data, info)


def test_upload_stores_the_optimised_photo(client, migrated_env):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    data = photo(2400, 1600)
    response = upload(client, demo["id"], data, "big.jpg", "image/jpeg")
    assert response.status_code == 201, response.text
    asset = response.json()
    assert (asset["width"], asset["height"]) == (1920, 1280)
    stored = migrated_env / "storage" / "uploads" / str(demo["id"])
    [path] = list(stored.iterdir())
    assert path.stat().st_size == asset["size"] < len(data)


def test_upload_keeps_the_original_when_switched_off(migrated_env, monkeypatch):
    monkeypatch.setenv("DEMO_OPTIMIZE_PHOTOS", "false")
    get_settings.cache_clear()
    try:
        from fastapi.testclient import TestClient

        from app.main import create_app
        with TestClient(create_app()) as client:
            lead = create_business(client)
            demo = create_demo(client, lead["id"], template="cafe")
            data = photo(2400, 1600)
            asset = upload(client, demo["id"], data, "big.jpg", "image/jpeg").json()
            assert (asset["width"], asset["height"]) == (2400, 1600)
            assert asset["size"] == len(data)
    finally:
        get_settings.cache_clear()
