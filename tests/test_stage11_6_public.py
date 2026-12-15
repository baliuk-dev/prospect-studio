"""Stage 11.6: publishing demos on the separate public server, its security and the
feedback flow back into the CRM (import -> review -> inbound interaction)."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.public_server import guard
from app.public_server.config import ConfigError, PublicConfig, load, read_env_file
from app.public_server.server import create_app as create_public_app
from tests.crm_data import error_code, set_status
from tests.demo_data import create_business, create_demo, png, upload

FORM = "application/x-www-form-urlencoded"


def site_root() -> Path:
    return get_settings().effective_public_site_dir


@pytest.fixture()
def public(client):
    """(main app client, public server client) on the same PUBLIC_SITE_DIR."""
    app = create_public_app(PublicConfig(site_dir=site_root()))
    with TestClient(app, base_url="http://demo.test") as public_client:
        yield client, public_client


def published(client, name="Кав'ярня «Ранок»", **body):
    lead = create_business(client, name)
    demo = create_demo(client, lead["id"])
    response = client.post(f"/api/demo-studio/demos/{demo['id']}/publication", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    token = data["url"].rstrip("/").rsplit("/", 1)[1]
    return lead, demo, data, token


def form_token(token: str, age: float = 10.0) -> str:
    return guard.form_token(guard.load_secret(site_root()), token, now=time.time() - age)


def send(public_client, token, *, reaction="LIKE", t=None, **extra):
    data = {"t": t or form_token(token), "reaction": reaction, **extra}
    return public_client.post(f"/d/{token}/feedback", data=data, follow_redirects=False)


def test_public_server_never_loads_the_app():
    code = ("import sys, app.public_server.server, app.public_server.__main__; "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] == 'sqlalchemy' or "
            "m.startswith(('app.core', 'app.database', 'app.models', 'app.services', "
            "'app.api', 'app.schemas', 'app.workers', 'app.main'))); print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parents[1], timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]"


def test_config_reads_env_file_and_refuses_the_app_port(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nPUBLIC_DEMO_PORT=8799\nexport STORAGE_DIR='data dir'\n"
                        "PUBLIC_FEEDBACK_ENABLED=false # off\n", encoding="utf-8")
    assert read_env_file(env_file)["STORAGE_DIR"] == "data dir"
    config = load({}, env_file)
    assert config.port == 8799 and config.feedback_enabled is False
    assert config.site_dir.name == "public_site" and config.site_dir.parent.name == "data dir"
    assert load({"PUBLIC_DEMO_PORT": "8791"}, env_file).port == 8791  # environment wins
    with pytest.raises(ConfigError):
        load({"PUBLIC_DEMO_PORT": "8000", "PORT": "8000"}, env_file)
    with pytest.raises(ConfigError):
        load({"PUBLIC_DEMO_PORT": "x"}, env_file)


def test_publish_writes_a_static_site_without_crm_data(public):
    client, public_client = public
    lead = create_business(client, "Перукарня «Ножиці»")
    client.patch(f"/api/crm/leads/{lead['id']}", json={"notes": "СЕКРЕТНА НОТАТКА"})
    demo = create_demo(client, lead["id"])
    assert upload(client, demo["id"], png(40, 30)).status_code == 201
    before = client.get(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert before["state"] == "none" and before["server"]["running"] is False
    response = client.post(f"/api/demo-studio/demos/{demo['id']}/publication",
                           json={"feedback_enabled": True})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["state"] == "published" and data["files_present"] and not data["outdated"]
    assert data["url"].startswith("http://127.0.0.1:59179/d/") and data["url"].endswith("/")
    token = data["url"].rstrip("/").rsplit("/", 1)[1]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
    folder = site_root() / "sites" / token
    manifest = json.loads((folder / "site.json").read_text(encoding="utf-8"))
    assert manifest["token"] == token and manifest["feedback"] is True
    assert {"index.html", "assets/css/style.css", "assets/js/main.js"} <= set(manifest["files"])
    html = (folder / "index.html").read_text(encoding="utf-8")
    assert "Ножиці" in html and "СЕКРЕТНА" not in html and "NEW" not in html
    history = client.get(f"/api/crm/leads/{lead['id']}/history").json()
    assert any("опубліковано на публічному сервері" in item["summary"] for item in history)

    page = public_client.get(f"/d/{token}/")
    assert page.status_code == 200
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp
    assert "script-src 'self'" in csp and "unsafe" not in csp
    for header, value in (("x-frame-options", "DENY"), ("x-content-type-options", "nosniff"),
                          ("referrer-policy", "no-referrer"), ("cache-control", "no-store")):
        assert page.headers[header] == value
    assert "noindex" in page.headers["x-robots-tag"] and "server" not in page.headers
    assert 'id="ps-feedback"' in page.text and 'href="/_ps/feedback.css"' in page.text
    assert page.text.index('id="ps-feedback"') > page.text.index("</main>") - 1
    assert public_client.get(f"/d/{token}/assets/css/style.css").headers[
        "content-type"].startswith("text/css")
    assert public_client.get(f"/d/{token}", follow_redirects=False).status_code == 308
    assert public_client.get("/_ps/feedback.css").status_code == 200
    assert public_client.get("/healthz").json() == {"ok": True, "service": "prospect-public"}


def test_only_manifest_files_are_served_and_404_is_identical(public):
    client, public_client = public
    _, _, _, token = published(client)
    folder = site_root() / "sites" / token
    (folder / "assets" / "css" / "extra.css").write_text("x", encoding="utf-8")
    unknown = public_client.get("/d/" + "A" * 43 + "/")
    assert unknown.status_code == 404
    for path in (f"/d/{token}/site.json", f"/d/{token}/assets/css/extra.css",
                 f"/d/{token}/index.html", f"/d/{token}/assets/../site.json",
                 f"/d/{token}/assets/%2e%2e/site.json", "/d/../../etc/passwd", "/",
                 "/api/crm/leads", "/p/" + token, "/d/short/", "/static/js/app.js"):
        response = public_client.get(path)
        assert response.status_code == 404, path
        assert response.text == unknown.text, path
        assert "default-src 'none'" in response.headers["content-security-policy"]
    assert public_client.post(f"/d/{token}/").status_code == 404
    assert public_client.request("PUT", f"/d/{token}/feedback").status_code == 404


def test_many_404_block_the_client_for_a_while(public):
    client, public_client = public
    _, _, _, token = published(client)
    for _ in range(30):
        public_client.get("/d/" + "B" * 43 + "/")
    blocked = public_client.get(f"/d/{token}/")
    assert blocked.status_code == 429 and blocked.headers["retry-after"] == "600"


def test_feedback_is_checked_stored_imported_and_accepted(public):
    client, public_client = public
    lead, demo, _, token = published(client)
    url = f"/d/{token}/feedback"
    # a fresh form (sent at once) and a forged token are refused
    early = send(public_client, token, t=form_token(token, age=0))
    assert early.status_code == 303 and early.headers["location"] == "./?fb=early#ps-feedback"
    assert send(public_client, token, t="1.2.3").headers["location"].startswith("./?fb=invalid")
    old = form_token(token, age=3 * 3600)
    assert send(public_client, token, t=old).headers["location"].startswith("./?fb=expired")
    assert send(public_client, token, reaction="LOVE").headers["location"].startswith(
        "./?fb=reaction")
    honeypot = send(public_client, token, website="http://spam")
    assert honeypot.headers["location"].startswith("./?fb=ok")  # pretends, stores nothing
    public_client.app.state.posts._events.clear()  # 5 forms per address per 10 minutes
    good_t = form_token(token)
    ok = send(public_client, token, t=good_t, reaction="CHANGES",
              comment="Додайте ціни\r\nі фото", name="Олена", contact="+380501112233")
    assert ok.status_code == 303 and ok.headers["location"] == "./?fb=ok#ps-feedback"
    assert send(public_client, token, t=good_t).headers["location"].startswith("./?fb=invalid")
    thanks = public_client.get(f"/d/{token}/?fb=ok")
    assert "Дякуємо" in thanks.text and "<form" not in thanks.text.split('id="ps-feedback"')[1]
    # transport checks
    assert public_client.post(url, content=b"a=1", headers={
        "content-type": "application/json"}).status_code == 415
    assert public_client.post(url, content=b"a" * 9000, headers={
        "content-type": FORM}).status_code == 413
    assert public_client.post(url, data={"t": form_token(token), "reaction": "LIKE"}, headers={
        "origin": "https://evil.example"}).status_code == 403

    assert public_client.get(f"/d/{token}/").status_code == 200  # one view
    public_client.app.state.store.flush_views()  # the server writes views every 15 s
    imported = client.post("/api/publishing/import")
    assert imported.status_code == 200 and imported.json()["feedback"] == 1
    assert imported.json()["views"] >= 1
    assert client.post("/api/publishing/import").json()["feedback"] == 0  # rows were removed
    listing = client.get("/api/feedback").json()
    assert listing["counts"] == {"NEW": 1, "ACCEPTED": 0, "SPAM": 0}
    item = listing["items"][0]
    assert item["reaction"] == "CHANGES" and item["comment"] == "Додайте ціни\nі фото"
    assert item["business_id"] == lead["id"] and item["demo_title"] == demo["title"]
    assert item["outcome"] == "REPLIED" and item["contact"] == "+380501112233"
    feed = client.get("/api/notifications").json()
    assert any(n["kind"] == "REPLY" and "Відгук на демо" in n["title"] for n in feed["items"])
    info = client.get(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert info["feedback_new"] == 1 and info["views_count"] >= 1

    accepted = client.post(f"/api/feedback/{item['id']}/accept", json={"crm_status": "CONTACTED"})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "ACCEPTED" and accepted.json()["interaction_id"]
    again = client.post(f"/api/feedback/{item['id']}/accept")
    assert again.status_code == 409 and error_code(again) == "already_accepted"
    interactions = client.get(f"/api/crm/leads/{lead['id']}/interactions").json()
    entry = next(i for i in interactions if i["id"] == accepted.json()["interaction_id"])
    assert entry["direction"] == "INBOUND" and entry["channel"] == "OTHER"
    assert "Додайте ціни" in entry["text"] and "Олена" in entry["text"]
    assert client.get(f"/api/crm/leads/{lead['id']}").json()["crm_status"] == "CONTACTED"


def test_spam_restore_and_post_limits(public):
    client, public_client = public
    _, _, _, token = published(client)
    codes = [send(public_client, token).headers["location"] for _ in range(6)]
    assert codes[:5] == ["./?fb=ok#ps-feedback"] * 5 and codes[5].startswith("./?fb=limit")
    client.post("/api/publishing/import")
    first = client.get("/api/feedback").json()["items"][0]
    spam = client.post(f"/api/feedback/{first['id']}/spam").json()
    assert spam["status"] == "SPAM"
    assert client.get("/api/feedback?status=SPAM").json()["total"] == 1
    assert client.post(f"/api/feedback/{first['id']}/restore").json()["status"] == "NEW"
    assert client.get("/api/feedback").json()["total"] == 5


def test_daily_caps_and_pending_limit(public, monkeypatch):
    client, public_client = public
    _, _, _, token = published(client)
    store = public_client.app.state.store
    assert store.accept(token, "n" * 24, "LIKE", None, None, None, per_demo=1) is None
    assert store.accept(token, "m" * 24, "LIKE", None, None, None, per_demo=1) == "limit"
    assert store.accept(token, "k" * 24, "LIKE", None, None, None, max_pending=1) == "limit"
    assert store.accept(token, "n" * 24, "LIKE", None, None, None) == "nonce"


def test_views_skip_bots_and_count_once_per_visitor(public):
    client, public_client = public
    _, demo, _, token = published(client)
    for _ in range(3):
        public_client.get(f"/d/{token}/")
    public_client.get(f"/d/{token}/", headers={"user-agent": "TelegramBot (like TwitterBot)"})
    public_client.get(f"/d/{token}/", headers={"x-forwarded-for": "203.0.113.5"})  # not trusted
    public_client.app.state.store.flush_views()
    client.post("/api/publishing/import")
    info = client.get(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert info["views_count"] == 1 and info["last_viewed_at"]


def test_feedback_switch_unpublish_and_new_token(public):
    client, public_client = public
    _, demo, _, token = published(client, feedback_enabled=False)
    page = public_client.get(f"/d/{token}/")
    assert page.status_code == 200 and "ps-feedback" not in page.text
    assert send(public_client, token).status_code == 404
    switched = client.patch(f"/api/demo-studio/demos/{demo['id']}/publication",
                            json={"feedback_enabled": True})
    assert switched.status_code == 200 and switched.json()["feedback_enabled"] is True
    assert "ps-feedback" in public_client.get(f"/d/{token}/").text
    # an edit makes the page outdated until it is published again (same address)
    spec = client.get(f"/api/demo-studio/demos/{demo['id']}").json()
    saved = client.put(f"/api/demo-studio/demos/{demo['id']}/spec",
                       json={"spec": spec["site_spec"], "revision": spec["revision"]})
    assert saved.status_code == 200
    gone = client.delete(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert gone["state"] == "unpublished" and gone["url"] is None
    assert not (site_root() / "sites" / token).exists()
    assert public_client.get(f"/d/{token}/").status_code == 404
    again = client.post(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert again["state"] == "published" and token not in again["url"]


def test_outdated_after_save_and_update_keeps_the_address(public):
    client, _ = public
    _, demo, data, token = published(client)
    detail = client.get(f"/api/demo-studio/demos/{demo['id']}").json()
    spec = detail["site_spec"]
    spec["meta"]["title"] = "Новий заголовок"
    saved = client.put(f"/api/demo-studio/demos/{demo['id']}/spec",
                       json={"spec": spec, "revision": detail["revision"]})
    assert saved.status_code == 200, saved.text
    assert client.get(f"/api/demo-studio/demos/{demo['id']}/publication").json()["outdated"]
    updated = client.post(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert updated["url"] == data["url"] and not updated["outdated"]
    html = (site_root() / "sites" / token / "index.html").read_text(encoding="utf-8")
    assert "Новий заголовок" in html


def test_do_not_contact_lead_cannot_be_published(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    set_status(client, lead["id"], "DO_NOT_CONTACT")
    response = client.post(f"/api/demo-studio/demos/{demo['id']}/publication")
    assert response.status_code == 409 and error_code(response) == "do_not_contact"
    info = client.get(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert info["state"] == "none" and info["blocked_reason"]


def test_deleting_a_demo_removes_its_page_and_sync_removes_orphans(public):
    client, public_client = public
    _, demo, _, token = published(client)
    orphan = site_root() / "sites" / ("Z" * 43)
    orphan.mkdir()
    (orphan / "site.json").write_text("{}", encoding="utf-8")
    deleted = client.request("DELETE", f"/api/demo-studio/demos/{demo['id']}?confirm=true")
    assert deleted.status_code in (200, 204), deleted.text
    assert not (site_root() / "sites" / token).exists()
    assert client.post("/api/publishing/import").json()["removed_sites"] == 1
    assert not orphan.exists()


def test_merge_moves_publications_and_feedback(public):
    client, public_client = public
    keep = create_business(client, "Аптека «Здоров'я»", phone="050 321 54 76")
    lead, demo, _, token = published(client, "Квіти Оксани")
    assert send(public_client, token).status_code == 303
    client.post("/api/publishing/import")
    from app.database.session import get_session_factory
    from app.models import Business
    from app.models.publishing import DemoFeedback, DemoPublication
    from app.services.deduplication.service import merge_businesses

    with get_session_factory()() as db:
        merge_businesses(db, keep=db.get(Business, keep["id"]), drop=db.get(Business, lead["id"]))
        db.commit()
        assert {p.business_id for p in db.query(DemoPublication)} == {keep["id"]}
        assert {f.business_id for f in db.query(DemoFeedback)} == {keep["id"]}
    assert (site_root() / "sites" / token).exists()  # still published, now for keep


def test_status_and_settings_of_the_public_address(client):
    status = client.get("/api/publishing/status").json()
    assert status["source"] == "local" and status["external"] is False
    assert status["local_address"] == "http://127.0.0.1:59179"  # conftest port
    bad = client.put("/api/publishing/settings", json={"base_url": "javascript:alert(1)"})
    assert bad.status_code == 422
    saved = client.put("/api/publishing/settings",
                       json={"base_url": "https://quiet-river.trycloudflare.com/"})
    assert saved.json()["base_url"] == "https://quiet-river.trycloudflare.com"
    status = client.get("/api/publishing/status?refresh=true").json()
    assert status["source"] == "settings" and status["external"] is True
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    url = client.post(f"/api/demo-studio/demos/{demo['id']}/publication").json()["url"]
    assert url.startswith("https://quiet-river.trycloudflare.com/d/")
    listing = client.get("/api/publishing/publications").json()
    assert [row["demo_site_id"] for row in listing["items"]] == [demo["id"]]


def test_form_token_signature_and_client_address():
    secret = b"k" * 32
    value = guard.form_token(secret, "T" * 43, now=1000)
    assert guard.check_form_token(secret, "T" * 43, value, now=1010)[1] is None
    assert guard.check_form_token(secret, "U" * 43, value, now=1010)[1] == "invalid"
    assert guard.check_form_token(b"x" * 32, "T" * 43, value, now=1010)[1] == "invalid"
    headers = {"cf-connecting-ip": "198.51.100.7", "x-forwarded-for": "10.0.0.1"}
    assert guard.client_ip("127.0.0.1", headers) == ("198.51.100.7", True)
    assert guard.client_ip("203.0.113.9", headers) == ("203.0.113.9", False)
    assert guard.client_ip("127.0.0.1", {"cf-connecting-ip": "not-an-ip"}) == ("127.0.0.1",
                                                                              False)
    window = guard.Window(2, 10)
    assert window.hit("a", 0) and window.hit("a", 1) and not window.hit("a", 2)
    assert window.hit("a", 11)


def test_blank_site_dir_means_the_default_folder_in_both_processes(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("STORAGE_DIR=data\nPUBLIC_SITE_DIR=\n", encoding="utf-8")
    assert load({}, env_file).site_dir.name == "public_site"
    assert load({"PUBLIC_SITE_DIR": "  "}, env_file).site_dir.name == "public_site"
    from app.core.config import Settings

    monkeypatch.setenv("PUBLIC_SITE_DIR", "")
    settings = Settings(_env_file=None)
    assert settings.public_site_dir is None
    assert settings.effective_public_site_dir == settings.storage_dir / "public_site"
