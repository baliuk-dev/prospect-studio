"""Demo Studio (stage 9) image uploads: only real raster images, random names inside the
demo's folder, strict size limits and safe serving. No network is used."""
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.errors import AppError
from app.services.demo_studio import assets as files
from tests.demo_data import (
    create_business,
    create_demo,
    detail,
    error_code,
    gif,
    jpeg,
    png,
    png_header,
    save,
    section,
    upload,
    webp,
)

SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


@pytest.fixture()
def demo(client):
    lead = create_business(client)
    return create_demo(client, lead["id"], template="cafe")


def stored_files(env, demo_id):
    folder = env / "storage" / "uploads" / str(demo_id)
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_formats_are_detected_by_content():
    assert files.sniff(png()) == "image/png" and files.dimensions(png(7, 5), "image/png") == (7, 5)
    assert files.sniff(jpeg()) == "image/jpeg"
    assert files.dimensions(jpeg(640, 480), "image/jpeg") == (640, 480)
    assert files.sniff(gif()) == "image/gif" and files.dimensions(gif(3, 9), "image/gif") == (3, 9)
    assert files.sniff(webp()) == "image/webp"
    assert files.dimensions(webp(300, 200), "image/webp") == (300, 200)
    assert files.sniff(SVG) is None and files.sniff(b"<html>") is None
    assert files.sniff(b"%PDF-1.7") is None


@pytest.mark.parametrize("name,data,mime,width,height", [
    ("photo.png", png(4, 3), "image/png", 4, 3),
    ("photo.JPG", jpeg(8, 6), "image/jpeg", 8, 6),
    ("photo.gif", gif(2, 2), "image/gif", 2, 2),
    ("photo.webp", webp(5, 4), "image/webp", 5, 4),
    ("photo.png", png(4, 3), "application/octet-stream", 4, 3),
])
def test_valid_images_are_stored_under_random_names(client, migrated_env, demo, name, data,
                                                    mime, width, height):
    response = upload(client, demo["id"], data, name, mime)
    assert response.status_code == 201, response.text
    asset = response.json()
    assert (asset["width"], asset["height"], asset["size"]) == (width, height, len(data))
    assert asset["original_name"] == name
    [stored] = stored_files(migrated_env, demo["id"])
    assert files.STORED_NAME.match(stored) and name.lower() not in stored

    served = client.get(asset["url"])
    assert served.status_code == 200 and served.content == data
    assert served.headers["content-type"] == asset["mime"]
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["content-security-policy"] == "default-src 'none'; sandbox"


@pytest.mark.parametrize("name,data,mime,code", [
    ("logo.svg", SVG, "image/svg+xml", "invalid_file_type"),
    ("logo.png", SVG, "image/png", "invalid_file_content"),
    ("page.html", b"<html><script>alert(1)</script>", "text/html", "invalid_file_type"),
    ("photo.png", b"GIF89a-not-a-png", "image/png", "invalid_file_content"),
    ("photo.png", jpeg(), "image/png", "invalid_file_content"),      # extension lies
    ("photo.jpg", jpeg(), "image/png", "invalid_file_content"),      # declared type lies
    ("photo.png", png(), "text/html", "invalid_file_type"),
    ("photo", png(), "image/png", "invalid_file_type"),
    ("photo.png.exe", png(), "image/png", "invalid_file_type"),
    ("empty.png", b"", "image/png", "invalid_file"),
    ("broken.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 10, "image/png", "invalid_file_content"),
    ("huge.png", png_header(9000, 10), "image/png", "image_too_large"),
    ("tall.gif", b"GIF89a" + (10).to_bytes(2, "little") + (8001).to_bytes(2, "little")
     + b"\x00" * 20, "image/gif", "image_too_large"),
])
def test_unsafe_files_are_rejected(client, migrated_env, demo, name, data, mime, code):
    response = upload(client, demo["id"], data, name, mime)
    assert response.status_code == 422, response.text
    assert error_code(response) == code
    assert stored_files(migrated_env, demo["id"]) == []
    assert detail(client, demo["id"])["assets"] == []


def test_upload_size_limit_comes_from_settings(env, monkeypatch):
    monkeypatch.setenv("DEMO_MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    from alembic import command

    from app.main import create_app
    from tests.helpers import make_alembic_config
    settings = get_settings()
    settings.ensure_directories()
    command.upgrade(make_alembic_config(settings.effective_database_url), "head")
    with TestClient(create_app()) as client:
        demo = create_demo(client, create_business(client)["id"])
        assert client.get("/api/demo-studio/catalog").json()["limits"]["upload_mb"] == 1
        big = png() + b"\x00" * (1024 * 1024)
        response = upload(client, demo["id"], big)
        assert response.status_code == 413 and error_code(response) == "file_too_large"
        assert upload(client, demo["id"], png()).status_code == 201


def test_file_names_cannot_escape_the_demo_folder(client, migrated_env, demo):
    response = upload(client, demo["id"], png(), "../../../app/main.png")
    assert response.status_code == 201
    assert response.json()["original_name"] == "main.png"
    weird = upload(client, demo["id"], png(), "..\\..\\x\u202e<b>gnp.png")
    assert weird.json()["original_name"] == "x<b>gnp.png"  # shown via textContent only
    assert len(stored_files(migrated_env, demo["id"])) == 2
    assert not (migrated_env / "storage" / "app").exists()

    settings = get_settings()
    for name in ("../../etc/passwd", "..", "a" * 32 + ".svg", "/etc/passwd", ""):
        with pytest.raises(AppError):
            files.stored_path(settings, demo["id"], name)
    with pytest.raises(ValueError):
        files.demo_dir(settings, 0)


def test_images_of_another_demo_are_not_served(client, demo):
    other = create_demo(client, create_business(client, "Інший", phone="+380501112233")["id"])
    asset = upload(client, demo["id"], png()).json()
    assert client.get(f"/api/demo-studio/demos/{other['id']}/assets/{asset['id']}/file"
                      ).status_code == 404
    assert client.get(f"/api/demo-studio/demos/{demo['id']}/assets/999/file").status_code == 404


def test_an_image_in_use_cannot_be_deleted(client, migrated_env, demo):
    used = upload(client, demo["id"], png()).json()
    spare = upload(client, demo["id"], png(2, 2)).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["image"] = used["id"]
    assert save(client, demo["id"], spec, 1).status_code == 200

    refused = client.delete(f"/api/demo-studio/demos/{demo['id']}/assets/{used['id']}")
    assert refused.status_code == 409 and error_code(refused) == "asset_in_use"
    assert refused.json()["error"]["details"]["sections"]
    assert client.delete(f"/api/demo-studio/demos/{demo['id']}/assets/{spare['id']}"
                         ).status_code == 200
    assert len(stored_files(migrated_env, demo["id"])) == 1
    assert client.get(spare["url"]).status_code == 404


def test_spec_cannot_reference_foreign_images(client, demo):
    other = create_demo(client, create_business(client, "Інший", phone="+380501112233")["id"])
    foreign = upload(client, other["id"], png()).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "gallery")["content"]["images"] = [{"image": foreign["id"], "caption": ""}]
    response = save(client, demo["id"], spec, 1)
    assert response.status_code == 422 and error_code(response) == "unknown_asset"
    html = client.post(f"/api/demo-studio/demos/{demo['id']}/preview",
                       json={"spec": spec}).json()["html"]
    assert foreign["url"] not in html


def test_number_of_images_is_limited(client, demo, monkeypatch):
    monkeypatch.setattr(files, "MAX_ASSETS", 2)
    assert upload(client, demo["id"], png()).status_code == 201
    assert upload(client, demo["id"], png()).status_code == 201
    response = upload(client, demo["id"], png())
    assert response.status_code == 409 and error_code(response) == "too_many_assets"
