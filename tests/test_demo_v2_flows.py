"""Demo Studio 2.0, stage 3: the template library inside the app, next to the old Demo Studio.

Every test runs on a temporary database, storage, public-site folder (conftest.env) and a
temporary template library (TEMPLATE_LIBRARY_DIR -> tests/library_fixtures.build_store: a
technical fixture, not a design). Covered: the renderer choice, creating a demo from a
template version, the pinned id / version / hash, reopening without a package change, safe
resource reading, preview, /p/, ZIP export and publication of new demos, the editor adapter,
the old publication / export, and independence of old demos from the library.
"""
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.public_server.config import PublicConfig
from app.public_server.layout import FILE_RE, read_manifest
from app.public_server.server import create_app as create_public_app
from app.services.demo_studio.renderer import render_site
from app.services.demo_studio.spec import SiteSpec, load_spec
from app.services.demo_studio2 import library
from app.services.demo_studio2.dispatch import is_v2
from app.services.demo_studio2.spec2 import LibrarySpec
from tests import library_fixtures as fx
from tests.demo_data import create_business, create_demo, detail, png, save, upload

API = "/api/demo-studio"
OLD_FILE_RE = r"^(index\.html|assets/(css|js|images)/[A-Za-z0-9][A-Za-z0-9._-]{0,80})$"


@pytest.fixture()
def store(tmp_path, monkeypatch):
    root = fx.build_store(tmp_path / "library")
    monkeypatch.setenv("TEMPLATE_LIBRARY_DIR", str(root))
    library.reset()
    yield root
    library.reset()


@pytest.fixture()
def app(client, store):
    return client


def new_demo(client, version=None, **body):
    new_demo.count = getattr(new_demo, "count", 0) + 1
    lead = create_business(client, f"Кав'ярня «Ранок» {new_demo.count}")
    payload = {"business_id": lead["id"], "template": "test-template", **body}
    if version:
        payload["version"] = version
    response = client.post(f"{API}/library/demos", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def ref_of(store, version):
    from app.services.template_library.registry import Registry
    entry = Registry(store).get_template("test-template", version)
    return {"template": "test-template", "version": version, "package_hash": entry.package_hash}


# ---------- the renderer choice ----------

def test_dispatch_rule():
    assert not is_v2({"schema_version": 1}) and not is_v2({"design_system": "apple_glass"}) and not is_v2(None)
    assert is_v2({"schema_version": 2})
    assert not is_v2(load_spec(json.loads(open("tests/golden/demo_v1/specs/rich__apple_glass__0.json", encoding="utf-8").read())))


def test_old_demos_use_the_old_renderer_and_new_ones_the_library(app, store):
    lead = create_business(app, "Стара кав'ярня")
    old = create_demo(app, lead["id"], template="cafe", design="premium_dark")
    new = new_demo(app)
    old_html = app.post(f"{API}/demos/{old['id']}/preview", json={"spec": detail(app, old["id"])["site_spec"]}).json()["html"]
    expected = render_site(load_spec(detail(app, old["id"])["site_spec"]), mode="preview", assets={},
                           img_src="http://testserver").html
    assert old_html == expected and 'data-design="premium_dark"' in old_html and "data-template=" not in old_html
    new_html = app.post(f"{API}/demos/{new['id']}/preview", json={"spec": detail(app, new["id"])["site_spec"]}).json()["html"]
    assert 'data-template="test-template@1.1.0"' in new_html and "/demo-studio/library/" in new_html
    from app.services.demo_studio import service
    assert isinstance(service.parse_spec(detail(app, old["id"])["site_spec"]), SiteSpec)
    assert isinstance(service.parse_spec(detail(app, new["id"])["site_spec"]), LibrarySpec)


def test_old_demos_keep_working_even_when_the_library_is_broken(app, store, tmp_path, monkeypatch):
    lead = create_business(app, "Стара кав'ярня")
    old = create_demo(app, lead["id"], template="restaurant", design="editorial_minimal")
    (store / "library.lock.json").write_text("{broken", encoding="utf-8")
    monkeypatch.setenv("TEMPLATE_LIBRARY_DIR", str(tmp_path / "does-not-exist"))
    library.reset()
    spec = detail(app, old["id"])["site_spec"]
    assert app.post(f"{API}/demos/{old['id']}/preview", json={"spec": spec}).status_code == 200
    assert save(app, old["id"], {**spec, "meta": {**spec["meta"], "title": "Нова назва"}}, 1).status_code == 200
    assert app.get(f"{API}/demos/{old['id']}/export").status_code == 200
    assert app.post(f"{API}/demos/{old['id']}/publication").status_code == 200
    assert app.post(f"{API}/demos", json={"business_id": lead["id"], "design": "modern_motion"}).status_code == 201


# ---------- creating a demo from a template version ----------

def test_create_from_a_specific_version_and_from_the_latest(app, store):
    pinned = new_demo(app, version="1.0.0")
    assert pinned["design_system"] == "test-template"
    spec = detail(app, pinned["id"])["site_spec"]
    assert spec["schema_version"] == 2 and spec["library"] == ref_of(store, "1.0.0")
    assert [s["slot"] for s in spec["sections"]] == ["hero", "menu"]
    assert spec["sections"][0]["content"]["title"].startswith("Кав'ярня «Ранок»") and spec["theme"]["palette"] == "ember"
    assert spec["sections"][1]["content"].get("items", []) == []              # nothing invented
    latest = new_demo(app, palette="silver")
    latest_spec = detail(app, latest["id"])["site_spec"]
    assert latest_spec["library"] == ref_of(store, "1.1.0") and latest_spec["theme"]["palette"] == "silver"
    versions = app.get(f"{API}/demos/{pinned['id']}/versions").json()["items"]
    assert versions[0]["version_no"] == 1 and versions[0]["kind"] == "generated"


@pytest.mark.parametrize("body,code", [
    ({"template": "other-template"}, "template_not_found"),                    # a draft
    ({"template": "no-such-template"}, "template_not_found"),
    ({"template": "test-template", "version": "9.9.9"}, "template_not_found"),
    ({"template": "test-template", "palette": "neon"}, "invalid_palette"),
])
def test_creation_errors(app, store, body, code):
    lead = create_business(app, "Кафе")
    response = app.post(f"{API}/library/demos", json={"business_id": lead["id"], **body})
    assert response.status_code == 422 and response.json()["error"]["code"] == code


def test_library_catalog_lists_only_usable_released_templates(app, store):
    items = app.get(f"{API}/library/templates").json()["items"]
    assert [(i["id"], i["version"]) for i in items] == [("test-template", "1.1.0")]


def test_real_built_in_library_has_noir_cinema_clinic_pure_and_aurora_glass(client, monkeypatch):
    monkeypatch.delenv("TEMPLATE_LIBRARY_DIR", raising=False)
    library.reset()
    items = client.get(f"{API}/library/templates").json()["items"]
    assert sorted(i["id"] for i in items) == ["aurora-glass", "beauty-spa", "clinic-pure", "noir-cinema"]   # stage 8: the fourth
    library.reset()


# ---------- saving id / version / hash and reopening ----------

def test_save_keeps_the_pinned_template_and_reopens_exactly(app, store):
    demo = new_demo(app, version="1.0.0")
    spec = detail(app, demo["id"])["site_spec"]
    spec["sections"][0]["content"]["title"] = "Нова назва"
    spec["sections"][1]["content"]["items"] = [{"name": "Еспресо", "price": "45 ₴"}]
    spec["scene"]["params"] = {"density": 0.3}
    saved = save(app, demo["id"], spec, 1)
    assert saved.status_code == 200, saved.text
    library.reset()                                                            # a fresh registry: like a restart
    again = detail(app, demo["id"])
    assert again["revision"] == 2 and again["site_spec"]["library"] == ref_of(store, "1.0.0")
    assert again["site_spec"]["sections"][1]["content"]["items"][0]["price"] == "45 ₴"
    assert again["site_spec"]["scene"]["params"] == {"density": 0.3}
    html = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": again["site_spec"], "mode": "public"}).json()["html"]
    assert "Еспресо" in html and "45 ₴" in html and 'data-template="test-template@1.0.0"' in html


@pytest.mark.parametrize("change", [
    lambda s: s["library"].update(version="1.1.0"),
    lambda s: s["library"].update(package_hash="0" * 64),
    lambda s: s["library"].update(template="other-template"),
])
def test_the_template_of_a_demo_cannot_be_switched(app, store, change):
    demo = new_demo(app, version="1.0.0")
    spec = detail(app, demo["id"])["site_spec"]
    change(spec)
    response = save(app, demo["id"], spec, 1)
    assert response.status_code in (409, 422) and detail(app, demo["id"])["revision"] == 1


def test_no_conversion_between_formats(app, store):
    new = new_demo(app)
    lead = create_business(app, "Стара кав'ярня")
    old = create_demo(app, lead["id"])
    old_spec, new_spec = detail(app, old["id"])["site_spec"], detail(app, new["id"])["site_spec"]
    for demo_id, spec in ((old["id"], new_spec), (new["id"], old_spec)):
        response = save(app, demo_id, spec, 1)
        assert response.status_code == 422 and response.json()["error"]["code"] == "format_pinned"
    assert detail(app, old["id"])["site_spec"]["schema_version"] == 1


@pytest.mark.parametrize("change,expect", [
    (lambda s: s["sections"].pop(0), "обов'язкова секція"),
    (lambda s: s["sections"][0].update(variant="centered"), "hero/fullbleed"),
    (lambda s: s["theme"].update(palette="neon"), "палітри"),
    (lambda s: s["scene"]["params"].update(density=5), "параметр сцени"),
    (lambda s: s["sections"][0]["content"].update(title="Х" * 61), "не більше 60"),
    (lambda s: s.update(category="hotel"), "категорія"),
])
def test_spec_must_fit_its_template(app, store, change, expect):
    demo = new_demo(app)
    spec = detail(app, demo["id"])["site_spec"]
    change(spec)
    response = save(app, demo["id"], spec, 1)
    assert response.status_code == 422 and expect in json.dumps(response.json(), ensure_ascii=False)


def test_a_changed_package_is_refused_not_rendered_differently(app, store):
    demo = new_demo(app, version="1.0.0")
    spec = detail(app, demo["id"])["site_spec"]
    css = store / "templates" / "test-template" / "1.0.0" / "styles" / "main.css"
    css.write_bytes(css.read_bytes().replace(b"60vh", b"61vh"))
    library.reset()
    response = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": spec})
    assert response.status_code == 409 and response.json()["error"]["code"] == "template_unavailable"
    assert app.get(f"{API}/demos/{demo['id']}/export").status_code == 409
    other = new_demo(app, version="1.1.0")                                     # the other version is unaffected
    assert app.post(f"{API}/demos/{other['id']}/preview", json={"spec": detail(app, other["id"])["site_spec"]}).status_code == 200


def test_history_restore_and_duplicate_keep_the_pin(app, store):
    demo = new_demo(app, version="1.0.0")
    spec = detail(app, demo["id"])["site_spec"]
    spec["sections"][0]["content"]["subtitle"] = "Тестовий підзаголовок"
    assert save(app, demo["id"], spec, 1).status_code == 200
    restored = app.post(f"{API}/demos/{demo['id']}/versions/1/restore", json={"revision": 2}).json()
    assert restored["spec"]["library"] == ref_of(store, "1.0.0") and "subtitle" not in json.dumps(restored["spec"]["sections"][0]["content"]).replace('"subtitle": ""', "")
    clone = app.post(f"{API}/demos/{demo['id']}/duplicate").json()
    copy = detail(app, clone["id"])
    assert copy["site_spec"]["schema_version"] == 2 and copy["site_spec"]["library"] == ref_of(store, "1.0.0")
    assert app.get(f"{API}/demos/{demo['id']}/versions/1/preview").status_code == 200


# ---------- editor ----------

def test_editor_adapter_and_page(app, store):
    demo = new_demo(app)
    assert app.get(f"/demo-studio/{demo['id']}").status_code == 200
    cat = app.get(f"{API}/demos/{demo['id']}/editor-catalog").json()
    assert [t["key"] for t in cat["sections"]] == ["hero", "menu", "faq"] and cat["designs"] == []
    assert cat["sections"][0]["variants"] == [{"key": "fullbleed", "label": "fullbleed"}]
    lib = cat["library"]
    assert lib["template"] == "test-template" and lib["version"] == "1.1.0" and lib["optional_types"] == ["faq"]
    assert [p["key"] for p in lib["palettes"]] == ["ember", "silver"] and lib["scene"]["params"]["density"]["max"] == 1
    assert cat["icons"] and cat["actions"]                                     # the shared form data is there
    spec = detail(app, demo["id"])["site_spec"]
    added = app.post(f"{API}/spec/sections", json={"spec": spec, "type": "faq"}).json()
    assert added["section_id"] == "faq" and [s["slot"] for s in added["spec"]["sections"]] == ["hero", "menu", "faq"]
    again = app.post(f"{API}/spec/sections", json={"spec": added["spec"], "type": "faq"})
    assert again.status_code == 422
    switched = app.post(f"{API}/spec/design", json={"spec": spec, "design": "apple_glass"})
    assert switched.status_code == 422 and switched.json()["error"]["code"] == "template_pinned"
    editable = app.post(f"{API}/demos/{demo['id']}/preview", json={"spec": added["spec"], "editable": True}).json()["html"]
    assert 'data-ps-edit="hero:title"' in editable and "ps-visual" in editable and 'data-ps-ph="list"' in editable
    lead = create_business(app, "Старе")
    old = create_demo(app, lead["id"])
    assert app.get(f"{API}/demos/{old['id']}/editor-catalog").status_code == 409


# ---------- resources ----------

def test_library_files_are_served_safely(app, store):
    ok = app.get("/demo-studio/library/font/test-sans/1.0.0/files/test-sans-cyrillic.woff2")
    assert ok.status_code == 200 and ok.headers["content-type"] == "font/woff2"
    assert ok.headers["access-control-allow-origin"] == "*" and ok.headers["x-content-type-options"] == "nosniff"
    assert "immutable" in ok.headers["cache-control"] and "sandbox" in ok.headers["content-security-policy"]
    assert app.get("/demo-studio/library/template/test-template/1.1.0/styles/main.css").headers["content-type"].startswith("text/css")
    for bad in ("template/test-template/1.1.0/template.json", "template/test-template/1.1.0/%2e%2e/1.0.0/styles/main.css",
                "template/test-template/1.1.0/%2e%2e/%2e%2e/library.lock.json", "template/other-template/2.0.0/styles/main.css",
                "template/test-template/1.1.0/styles/missing.css", "secret/test-template/1.1.0/x.css",
                "template/test-template/1.1.0/styles%5cmain.css", "font/test-sans/1.0.0/../../../../../../windows/win.ini"):
        response = app.get(f"/demo-studio/library/{bad}")
        assert response.status_code == 404, bad
    css = store / "templates" / "test-template" / "1.1.0" / "styles" / "main.css"
    css.write_bytes(css.read_bytes() + b" ")
    assert app.get("/demo-studio/library/template/test-template/1.1.0/styles/main.css").status_code == 404


def test_preview_page_csp_allows_only_the_library_route(app, store):
    demo = new_demo(app)
    page = app.get(f"{API}/demos/{demo['id']}/preview")
    csp = page.headers["content-security-policy"]
    assert "http://testserver/demo-studio/library/" in csp and "sandbox allow-scripts" in csp
    assert "https://" not in csp.replace("https://schema.org", "")
    html = page.text
    assert '<link rel="stylesheet" href="http://testserver/demo-studio/library/engine/core/1.0.0/files/engine.css">' in html
    assert 'data-scene="smoke"' in html and "/demo-studio/library/vendor/three/0.187.0/files/three-test.js" in html
    assert "@font-face" in html and "test-serif-cyrillic.woff2" in html


# ---------- /p/, ZIP and publication of new demos ----------

def test_client_link_of_a_new_demo(app, store):
    demo = new_demo(app)
    share = app.post(f"{API}/demos/{demo['id']}/share").json()
    token = share["url"].rstrip("/").split("/")[-1]
    page = app.get(f"/p/{token}")
    assert page.status_code == 200 and 'data-mode="public"' in page.text and 'data-template="test-template@1.1.0"' in page.text
    assert "http://testserver/demo-studio/library/" in page.headers["content-security-policy"]
    assert page.headers["x-frame-options"] == "DENY" and "sandbox" in page.headers["content-security-policy"]


def test_zip_export_of_a_new_demo_is_complete_and_offline(app, store):
    demo = new_demo(app)
    assert upload(app, demo["id"], png(6, 4)).status_code == 201
    spec = detail(app, demo["id"])["site_spec"]
    spec["sections"][0]["content"]["image"] = app.get(f"{API}/demos/{demo['id']}/assets").json()[0]["id"]
    assert save(app, demo["id"], spec, 1).status_code == 200
    response = app.get(f"{API}/demos/{demo['id']}/export")
    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    stem = archive.namelist()[0].split("/")[0]
    names = {n[len(stem) + 1:] for n in archive.namelist()}
    for need in ("index.html", "README.md", "assets/css/style.css", "assets/js/main.js", "assets/css/tpl-styles-main.css",
                 "assets/js/core-1.0.0-files-motion.js", "assets/js/three-0.187.0-files-three-test.js",
                 "assets/fonts/test-sans-1.0.0-files-test-sans-cyrillic.woff2", "assets/images/tpl-images-poster.png",
                 "assets/licenses/three-0.187.0-three.txt", "assets/images/hero-1.png"):
        assert need in names, need
    import re
    assert all(re.match(FILE_RE.pattern, n) for n in names - {"README.md"}), names
    html = archive.read(f"{stem}/index.html").decode("utf-8")
    assert "http://" not in html.replace("http://www.w3.org", "") and 'href="assets/css/tpl-styles-main.css"' in html
    assert 'data-scene-src="assets/js/three-0.187.0-files-three-test.js"' in html and 'src="assets/images/hero-1.png"' in html
    css = archive.read(f"{stem}/assets/css/style.css").decode("utf-8")
    assert "url(\"../fonts/test-sans-1.0.0-files-test-sans-cyrillic.woff2\")" in css
    readme = archive.read(f"{stem}/README.md").decode("utf-8")
    assert "test-template" in readme and "assets/licenses/" in readme


def test_publication_of_a_new_demo_is_served_by_the_public_server(app, store):
    demo = new_demo(app)
    published = app.post(f"{API}/demos/{demo['id']}/publication")
    assert published.status_code == 200, published.text
    token = published.json()["url"].rstrip("/").rsplit("/", 1)[1]
    root = get_settings().effective_public_site_dir
    assert str(get_settings().storage_dir) in str(root)                        # temporary, never real sites
    manifest = read_manifest(root / "sites" / token)
    assert manifest is not None and "assets/fonts/test-sans-1.0.0-files-test-sans-cyrillic.woff2" in manifest["files"]
    with TestClient(create_public_app(PublicConfig(site_dir=root)), base_url="http://demo.test") as public:
        page = public.get(f"/d/{token}/")
        assert page.status_code == 200 and 'data-template="test-template@1.1.0"' in page.text
        font = public.get(f"/d/{token}/assets/fonts/test-sans-1.0.0-files-test-sans-cyrillic.woff2")
        assert font.status_code == 200 and font.headers["content-type"] == "font/woff2"
        assert public.get(f"/d/{token}/assets/licenses/three-0.187.0-three.txt").headers["content-type"].startswith("text/plain")


def test_old_publication_and_export_are_unchanged(app, store):
    import re
    lead = create_business(app, "Стара кав'ярня")
    old = create_demo(app, lead["id"], template="cafe", design="apple_glass")
    published = app.post(f"{API}/demos/{old['id']}/publication").json()
    token = published["url"].rstrip("/").rsplit("/", 1)[1]
    manifest = read_manifest(get_settings().effective_public_site_dir / "sites" / token)
    assert manifest["files"] == ["index.html", "assets/css/style.css", "assets/js/main.js"]
    assert all(re.match(OLD_FILE_RE, f) for f in manifest["files"])           # fits the OLD public-server rule
    archive = zipfile.ZipFile(io.BytesIO(app.get(f"{API}/demos/{old['id']}/export").content))
    names = sorted(n.split("/", 1)[1] for n in archive.namelist())
    assert names == ["README.md", "assets/css/style.css", "assets/js/main.js", "index.html"]
    readme = archive.read(archive.namelist()[-1] if archive.namelist()[-1].endswith("README.md") else
                          next(n for n in archive.namelist() if n.endswith("README.md"))).decode("utf-8")
    assert "Дизайн: Apple Glass" in readme and "бібліотеки" not in readme
