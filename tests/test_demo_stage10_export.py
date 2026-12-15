"""Stage 10: ZIP export (a standalone static site) and the visual editing layer of the
editor preview (present only there, never in the public page or the export)."""
import io
import re
import zipfile

import pytest

from app.core.config import get_settings
from app.services.demo_studio.export import export_stem
from app.services.demo_studio.renderer import render_site
from app.services.demo_studio.service import parse_spec
from tests.demo_data import (
    ALL_DESIGNS,
    create_business,
    create_demo,
    detail,
    jpeg,
    png,
    save,
    section,
    upload,
)

API = "/api/demo-studio/demos"
EDITOR_MARKERS = ("data-ps-edit", "data-ps-img", "data-ps-ph", "data-ps-action",
                  "ps:editstart", "ps-chip", "data-ps-type")


def html_tag(html: str) -> str:
    return re.search(r"<html[^>]*>", html).group(0)


def export(client, demo_id: int):
    response = client.get(f"{API}/{demo_id}/export")
    assert response.status_code == 200, response.text
    return response, zipfile.ZipFile(io.BytesIO(response.content))


def demo_with_photos(client, name="Кав'ярня «Ранок»"):
    lead = create_business(client, name, email="hello@ranok.ua",
                           instagram="https://instagram.com/ranok", address="вул. Липова, 3",
                           city_name="Львів")
    demo = create_demo(client, lead["id"], template="cafe", design="modern_motion")
    hero = upload(client, demo["id"], png(8, 5)).json()
    shot = upload(client, demo["id"], jpeg(), name="shot.jpg", mime="image/jpeg").json()
    unused = upload(client, demo["id"], png(3, 3)).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["image"] = hero["id"]
    gallery = next(s for s in spec["sections"] if s["type"] == "gallery")
    gallery["content"]["images"] = [{"image": shot["id"], "caption": "Зал"},
                                    {"image": hero["id"], "caption": "Ще раз"}]
    gallery["visible"] = True
    assert save(client, demo["id"], spec, 1).status_code == 200, "save"
    return lead, demo, {"hero": hero, "shot": shot, "unused": unused}


def test_zip_is_a_standalone_site_with_relative_paths(client):
    lead, demo, photos = demo_with_photos(client)
    other = create_demo(client, lead["id"], template="cafe")
    upload(client, other["id"], png(9, 9))
    response, archive = export(client, demo["id"])
    stem = f"{demo['id']}-kavyarnya-ranok-website"
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == f'attachment; filename="{stem}.zip"'
    assert response.headers["cache-control"] == "no-store"
    assert sorted(archive.namelist()) == sorted([
        f"{stem}/index.html", f"{stem}/README.md", f"{stem}/assets/css/style.css",
        f"{stem}/assets/js/main.js", f"{stem}/assets/images/hero-1.png",
        f"{stem}/assets/images/gallery-1.jpg"])
    assert archive.testzip() is None
    assert archive.read(f"{stem}/assets/images/hero-1.png") == png(8, 5)
    assert archive.read(f"{stem}/assets/images/gallery-1.jpg") == jpeg()

    html = archive.read(f"{stem}/index.html").decode("utf-8")
    assert '<link rel="stylesheet" href="assets/css/style.css">' in html
    assert '<script src="assets/js/main.js"></script>' in html
    assert 'src="assets/images/hero-1.png"' in html and 'src="assets/images/gallery-1.jpg"' in html
    assert "tel:+380671234567" in html and "mailto:hello@ranok.ua" in html
    assert "https://www.instagram.com/ranok" in html
    assert "ps-visual" not in html_tag(html)
    for leak in ("/api/", "testserver", "storage", "uploads", "C:\\", "file://",
                 "Content-Security-Policy", "<style>", "Додайте", *EDITOR_MARKERS):
        assert leak not in html, leak
    css = archive.read(f"{stem}/assets/css/style.css").decode("utf-8")
    js = archive.read(f"{stem}/assets/js/main.js").decode("utf-8")
    assert css.strip() and js.strip() and "ps-chip" not in css and "ps:editstart" not in js
    assert not re.search(r"url\((?!data:|#)", css)          # no external CSS resources
    assert "fetch(" not in js and "XMLHttpRequest" not in js

    readme = archive.read(f"{stem}/README.md").decode("utf-8")
    assert "index.html" in readme and "Google Maps" in readme and "фото сайту (2 шт.)" in readme
    for info in archive.infolist():
        assert not info.filename.startswith(("/", "..")) and "\\" not in info.filename
        assert ".." not in info.filename.split("/")
        assert not info.filename.endswith((".py", ".env", ".db", ".sqlite", ".log"))
    assert list(get_settings().exports_dir.glob("export-*")) == []   # temp file removed
    history = client.get(f"/api/crm/leads/{lead['id']}/history").json()
    assert history[0]["action"] == "exported" and history[0]["entity_id"] == demo["id"]


def test_zip_holds_only_the_saved_state_and_no_crm_data(client):
    lead, demo, photos = demo_with_photos(client)
    client.post(f"/api/crm/leads/{lead['id']}/interactions",
                json={"kind": "NOTE", "text": "Секретна нотатка менеджера"})
    client.patch(f"/api/crm/leads/{lead['id']}", json={"crm_status": "INTERESTED"})
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["title"] = "Незбережений заголовок"
    client.post(f"{API}/{demo['id']}/preview", json={"spec": spec})
    _, archive = export(client, demo["id"])
    everything = b"".join(archive.read(name) for name in archive.namelist())
    for secret in ("Незбережений заголовок", "Секретна нотатка", "INTERESTED", "crm_status"):
        assert secret.encode("utf-8") not in everything, secret
    assert f"/media/{photos['unused']['id']}".encode() not in everything


def test_hidden_sections_and_their_photos_stay_out_of_the_zip(client):
    lead, demo, photos = demo_with_photos(client)
    spec = detail(client, demo["id"])["site_spec"]
    next(s for s in spec["sections"] if s["type"] == "gallery")["visible"] = False
    assert save(client, demo["id"], spec, 2).status_code == 200
    _, archive = export(client, demo["id"])
    images = [n for n in archive.namelist() if "/assets/images/" in n]
    assert [n.rsplit("/", 1)[1] for n in images] == ["hero-1.png"]


@pytest.mark.parametrize("name, expected", [
    ("Кав'ярня «Ранок»", "kavyarnya-ranok"), ("../../etc/passwd", "etc-passwd"),
    ('Кафе "Сонце" <script>', "kafe-sontse-script"), ("☕☕☕", "demo"),
    ("Дуже " * 30, None)])
def test_export_name_is_safe_ascii(name, expected):
    class Demo:
        id, title = 316, "Демо"

    class Business:
        pass

    business = Business()
    business.name = name
    stem = export_stem(Demo(), business)
    assert re.fullmatch(r"316-[a-z0-9]+(-[a-z0-9]+)*-website", stem), stem
    assert len(stem) <= 60
    if expected:
        assert stem == f"316-{expected}-website"


def test_export_of_an_unknown_demo_is_404(client):
    assert client.get(f"{API}/999/export").status_code == 404


def all_sections_spec(client, design: str) -> tuple[dict, dict]:
    lead = create_business(client, f"Студія {design}")
    demo = create_demo(client, lead["id"], template="cafe", design=design)
    spec = detail(client, demo["id"])["site_spec"]
    catalog = client.get("/api/demo-studio/catalog").json()
    present = {s["type"] for s in spec["sections"]}
    for kind in [s["key"] for s in catalog["sections"]]:
        if kind not in present:
            spec = client.post("/api/demo-studio/spec/sections",
                               json={"spec": spec, "type": kind}).json()["spec"]
    for item in spec["sections"]:
        item["visible"] = True
    return demo, spec


@pytest.mark.parametrize("design", ALL_DESIGNS)
def test_visual_editing_marks_every_section_in_the_editable_preview_only(client, design):
    demo, spec = all_sections_spec(client, design)
    assert len({s["type"] for s in spec["sections"]}) == 14

    def preview(**options) -> str:
        response = client.post(f"{API}/{demo['id']}/preview", json={"spec": spec, **options})
        assert response.status_code == 200, response.text
        return response.json()["html"]

    editable = preview(editable=True)
    assert "ps-visual" in html_tag(editable) and "ps:editstart" in editable
    for item in spec["sections"]:
        assert f'data-ps-type="{item["type"]}"' in editable, item["type"]
        assert re.search(rf'data-ps-(edit|path|list|img)="{item["id"]}:', editable), item["type"]
    hero = section(spec, "hero")
    assert 'data-ps-edit="hero:title" data-ps-max=' in editable
    assert 'data-ps-action="hero:primary"' in editable or hero["content"].get("primary") is None

    for html in (preview(), preview(mode="public"), preview(mode="public", editable=True)):
        assert "ps-visual" not in html_tag(html)
        for marker in EDITOR_MARKERS:
            assert marker not in html, marker
    assert "Додайте" not in preview(mode="public")


def test_the_renderer_refuses_an_editable_public_page(client):
    _, spec = all_sections_spec(client, "apple_glass")
    model = parse_spec(spec)
    with pytest.raises(ValueError):
        render_site(model, mode="public", editable=True)
    with pytest.raises(ValueError):
        render_site(model, mode="export", editable=True)
    exported = render_site(model, mode="export")
    assert "Content-Security-Policy" not in exported.html
    assert exported.css and exported.js and "<style>" not in exported.html


def test_preview_mode_is_validated(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    for body in ({"mode": "export"}, {"mode": "admin"}, {"editable": "maybe"}):
        assert client.post(f"{API}/{demo['id']}/preview", json=body).status_code == 422
