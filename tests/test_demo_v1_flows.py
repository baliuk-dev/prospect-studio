"""Demo Studio 2.0, stage 1: the OLD (v1) Demo Studio through its real routes.

For one rich demo of every v1 design (temporary database and storage of the test):
save -> reopen, editor preview (plain / visual editing / client mode), "Відкрити окремо",
version history, restore, the client link /p/{token}, the ZIP export, the publication on
the public demo server, duplication, the editor page and its server-side operations.
Each output must be exactly what the unchanged v1 renderer gives for the same spec
(tests/test_demo_v1_golden.py pins the renderer itself to the golden files).
"""
import io
import json
import re
import zipfile

import pytest

from app.api.routes.demo_studio import PREVIEW_SANDBOX
from app.core.config import get_settings
from app.services.demo_studio.export import site_images
from app.services.demo_studio.generator import new_section, restyle
from app.services.demo_studio.renderer import AssetRef, render_site
from app.services.demo_studio.spec import load_spec, spec_json
from tests import demo_v1_cases as v1
from tests.demo_data import ALL_DESIGNS, create_business, create_demo, detail, png, save, upload

pytestmark = pytest.mark.usefixtures("isolated_public_dir")
API = "/api/demo-studio"


@pytest.fixture()
def isolated_public_dir(monkeypatch):
    # Empty = the default folder inside the test's temporary STORAGE_DIR, never a real one.
    monkeypatch.setenv("PUBLIC_SITE_DIR", "")


def without_id(spec: dict) -> dict:
    return {**spec, "business": {k: v for k, v in spec["business"].items() if k != "id"}}


def rich_demo(client, design: str):
    """A demo of the design with the rich v1 spec saved over the generated one."""
    # the business card itself does not matter: the demo keeps its own copy of the data
    lead = create_business(client, "Кав'ярня «Ранок» & Co")
    demo = create_demo(client, lead["id"], template="cafe", design=design)
    for i in v1.ASSET_IDS:
        response = upload(client, demo["id"], png(4 + i, 3), name=f"p{i}.png")
        assert response.status_code == 201, response.text
    ids = [a["id"] for a in client.get(f"{API}/demos/{demo['id']}/assets").json()]
    assert sorted(ids) == list(v1.ASSET_IDS)          # fresh database: the golden ids
    generated = detail(client, demo["id"])
    spec = v1.CASES_RICH[design]
    saved = save(client, demo["id"], spec, generated["revision"])
    assert saved.status_code == 200, saved.text
    return demo, generated, spec


def refs(client, demo_id: int, url) -> dict:
    return {a["id"]: AssetRef(url=url(a["id"]), width=a["width"], height=a["height"])
            for a in client.get(f"{API}/demos/{demo_id}/assets").json()}


v1.CASES_RICH = {d: v1.rich_spec(d, 0) for d in ALL_DESIGNS}


@pytest.mark.parametrize("design", ALL_DESIGNS)
def test_save_reopen_preview_history_of_an_old_demo(client, design):
    demo, generated, spec = rich_demo(client, design)
    did = demo["id"]
    reopened = detail(client, did)
    assert reopened["revision"] == generated["revision"] + 1
    assert v1.canonical(without_id(reopened["site_spec"])) == v1.canonical(without_id(spec)), "reopened != saved"
    assert reopened["design_system"] == design and reopened["category_template"] == "cafe"

    origin = "http://testserver"
    app_refs = refs(client, did, lambda a: f"{origin}/api/demo-studio/demos/{did}/assets/{a}/file")
    parsed = load_spec({**spec, "business": {**spec["business"], "id": reopened["site_spec"]["business"]["id"]}})

    def expected(mode, **kw):
        return render_site(parsed, mode=mode, assets=app_refs, img_src=origin, **kw)

    # editor preview of the unsaved state, with and without visual editing; client mode
    for body, kw, mode in (({"editable": False}, {}, "preview"), ({"editable": True}, {"editable": True}, "preview"),
                           ({"settle": True, "editable": True}, {"editable": True, "settle": True}, "preview"),
                           ({"mode": "public"}, {}, "public")):
        result = client.post(f"{API}/demos/{did}/preview", json={"spec": reopened["site_spec"], **body}).json()
        want = expected(mode, **kw)
        assert result["html"] == want.html, f"editor preview {body} differs"
        assert result["sections"] == want.sections and result["skipped"] == want.skipped

    # "Відкрити окремо": saved state, public mode, sandbox CSP
    page = client.get(f"{API}/demos/{did}/preview")
    want = expected("public")
    assert page.text == want.html
    assert page.headers["content-security-policy"] == f"{want.csp}; {PREVIEW_SANDBOX}"
    assert page.headers["x-frame-options"] == "SAMEORIGIN" and page.headers["cache-control"] == "no-store"

    # history: the generated version is still there, previewable and restorable
    versions = client.get(f"{API}/demos/{did}/versions").json()["items"]
    assert [v["version_no"] for v in versions] == [2, 1]
    first = client.get(f"{API}/demos/{did}/versions/1/preview")
    assert first.text == render_site(load_spec(generated["site_spec"]), mode="public", assets=app_refs, img_src=origin).html
    restored = client.post(f"{API}/demos/{did}/versions/1/restore", json={"revision": reopened["revision"]})
    assert restored.status_code == 200, restored.text
    assert v1.canonical(restored.json()["spec"]) == v1.canonical(generated["site_spec"])
    back = client.post(f"{API}/demos/{did}/versions/2/restore", json={"revision": restored.json()["demo"]["revision"]})
    assert v1.canonical(without_id(back.json()["spec"])) == v1.canonical(without_id(spec))


@pytest.mark.parametrize("design", ALL_DESIGNS)
def test_client_link_zip_and_publication_of_an_old_demo(client, design):
    demo, _, spec = rich_demo(client, design)
    did = demo["id"]
    saved = detail(client, did)
    parsed = load_spec(saved["site_spec"])

    # client link /p/{token}
    token = client.post(f"{API}/demos/{did}/share").json()["token"] if "token" in client.get(f"{API}/demos/{did}/share").json() \
        else None
    share = client.post(f"{API}/demos/{did}/share").json()
    token = share.get("token") or share["url"].rstrip("/").split("/")[-1]
    page = client.get(f"/p/{token}")
    assert page.status_code == 200
    used = {i for i in v1.ASSET_IDS}
    public_refs = {a: r for a, r in refs(client, did, lambda a: f"{token}/media/{a}").items() if a in used}
    want = render_site(parsed, mode="public", assets=public_refs, img_src="'self' http://testserver")
    assert page.text == want.html
    policy = want.csp.rsplit("; frame-ancestors", 1)[0]
    assert page.headers["content-security-policy"] == f"{policy}; frame-ancestors 'none'; {PREVIEW_SANDBOX}"
    for header, value in (("x-frame-options", "DENY"), ("x-robots-tag", "noindex, nofollow"), ("cache-control", "no-store")):
        assert page.headers[header] == value
    assert client.get(f"/p/{token}/media/1").headers["content-type"] == "image/png"

    # ZIP export
    response = client.get(f"{API}/demos/{did}/export")
    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = archive.namelist()
    stem = names[0].split("/")[0]
    assert all(n.startswith(stem + "/") for n in names) and re.fullmatch(rf"{did}-[a-z0-9-]+-website", stem)
    images = site_images(parsed)
    expected_files = {"index.html", "assets/css/style.css", "assets/js/main.js", "README.md"} \
        | {f"assets/images/{base}.png" for _, base in images}
    assert {n[len(stem) + 1:] for n in names} == expected_files
    export_refs = {i: AssetRef(url=f"assets/images/{base}.png", width=r.width, height=r.height)
                   for (i, base), r in ((ib, refs(client, did, str)[ib[0]]) for ib in images)}
    want = render_site(parsed, mode="export", assets=export_refs)
    read = lambda n: archive.read(f"{stem}/{n}").decode("utf-8")  # noqa: E731
    assert read("index.html") == want.html
    assert read("assets/css/style.css") == want.css and read("assets/js/main.js") == want.js
    readme = v1.normalize_readme(read("README.md"), stem, did, saved["revision"])
    golden = (v1.html_file(f"rich:{design}:0", "readme").with_suffix(".md")).read_text(encoding="utf-8")
    assert readme == golden.replace("фото сайту (8 шт.)", f"фото сайту ({len(images)} шт.)")

    # publication on the public demo server (temporary PUBLIC_SITE_DIR)
    published = client.post(f"{API}/demos/{did}/publication")
    assert published.status_code == 200, published.text
    sites = get_settings().effective_public_site_dir / "sites"
    folders = [p for p in sites.iterdir() if p.is_dir()]
    assert len(folders) == 1 and str(get_settings().storage_dir) in str(sites)
    folder = folders[0]
    manifest = json.loads((folder / "site.json").read_text(encoding="utf-8"))
    assert set(manifest) == {"format", "token", "feedback", "revision", "published_at", "files"}
    assert manifest["token"] == folder.name and manifest["revision"] == saved["revision"] and manifest["feedback"] is True
    assert set(manifest["files"]) == expected_files - {"README.md"}
    assert (folder / "index.html").read_text(encoding="utf-8") == want.html
    assert (folder / "assets/css/style.css").read_text(encoding="utf-8") == want.css
    assert (folder / "assets/js/main.js").read_text(encoding="utf-8") == want.js


def test_duplicate_keeps_the_old_demo_and_its_spec(client):
    demo, _, spec = rich_demo(client, "premium_dark")
    original = detail(client, demo["id"])
    clone = client.post(f"{API}/demos/{demo['id']}/duplicate").json()
    copy = detail(client, clone["id"])
    mapping = dict(zip(sorted(a["id"] for a in client.get(f"{API}/demos/{demo['id']}/assets").json()),
                       sorted(a["id"] for a in client.get(f"{API}/demos/{clone['id']}/assets").json())))
    remapped = json.loads(re.sub(r'"(image|image_2|photo)": (\d+)',
                                 lambda m: f'"{m.group(1)}": {mapping[int(m.group(2))]}',
                                 json.dumps(original["site_spec"], ensure_ascii=False)))
    assert v1.canonical(copy["site_spec"]) == v1.canonical(remapped)
    assert v1.canonical(detail(client, demo["id"])["site_spec"]) == v1.canonical(original["site_spec"])


def test_editor_page_and_server_side_editor_operations(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="restaurant", design="modern_motion")
    page = client.get(f"/demo-studio/{demo['id']}")
    assert page.status_code == 200
    html = page.text
    for marker in ('id="de-root"', f'data-demo-id="{demo["id"]}"', 'id="de-save"', 'id="de-undo"', 'id="de-redo"',
                   'id="de-stage"', 'id="de-client"', 'id="de-export"', 'data-device="mobile"',
                   *(f'id="de-tab-{t}"' for t in ("sections", "design", "business", "photos", "history", "client"))):
        assert marker in html, marker
    scripts = re.findall(r'<script src="(/static/js/[^"]+)"', html)
    for name in ("dom.js", "crm-common.js", "demo-common.js", "demo-history.js", "demo-model.js",
                 "demo-publish.js", "demo-editor.js"):
        assert f"/static/js/{name}" in scripts
    assert scripts.index("/static/js/demo-editor.js") > scripts.index("/static/js/demo-model.js")
    assert '/static/css/demo-studio.css' in html

    assert client.get(f"{API}/catalog").json() == json.loads(json.dumps(v1.catalog()))
    spec = detail(client, demo["id"])["site_spec"]
    added = client.post(f"{API}/spec/sections", json={"spec": spec, "type": "faq", "after": "about"}).json()
    want_spec, want_id = new_section(load_spec(spec), "faq", after="about")
    assert added["section_id"] == want_id and added["spec"] == spec_json(want_spec)
    switched = client.post(f"{API}/spec/design", json={"spec": spec, "design": "premium_dark", "palette": "burgundy"}).json()
    assert switched["spec"] == spec_json(restyle(load_spec(spec), "premium_dark", "burgundy"))


def test_old_demos_list_keeps_design_labels_and_colours(client):
    lead = create_business(client)
    for design in ALL_DESIGNS:
        create_demo(client, lead["id"], template="cafe", design=design)
    items = client.get(f"{API}/demos").json()["items"]
    labels = {i["design_system"]: i["design_label"] for i in items}
    assert labels == {"apple_glass": "Apple Glass", "premium_dark": "Premium Dark",
                      "editorial_minimal": "Editorial Minimal", "modern_motion": "Modern Motion"}
    assert all(set(i["colors"]) == {"background", "surface", "text", "accent", "accent_2"} for i in items)
    for design in ALL_DESIGNS:
        assert [i["design_system"] for i in client.get(f"{API}/demos", params={"design": design}).json()["items"]] == [design]
