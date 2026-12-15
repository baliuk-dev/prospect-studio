"""Stage 10: version history (create, list, preview, restore, limit) and photos that
a saved version still needs. Real app, temporary database, no network."""
from sqlalchemy import delete

from app.core.config import get_settings
from app.models import DemoVersion
from app.services.demo_studio.history import content_hash, describe_changes
from tests.demo_data import (
    create_business,
    create_demo,
    detail,
    error_code,
    png,
    save,
    section,
    upload,
)

API = "/api/demo-studio/demos"


def versions(client, demo_id: int) -> dict:
    response = client.get(f"{API}/{demo_id}/versions")
    assert response.status_code == 200, response.text
    return response.json()


def edit_hero(client, demo_id: int, title: str, revision: int) -> dict:
    spec = detail(client, demo_id)["site_spec"]
    section(spec, "hero")["content"]["title"] = title
    response = save(client, demo_id, spec, revision)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_save_adds_a_version_only_when_something_changed(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    first = versions(client, demo["id"])
    assert [v["version_no"] for v in first["items"]] == [1]
    assert first["items"][0]["kind"] == "generated" and first["items"][0]["is_current"]
    assert first["limit"] == 30 and first["revision"] == 1

    saved = edit_hero(client, demo["id"], "Найкраща кава району", 1)
    assert saved["demo"]["revision"] == 2
    listed = versions(client, demo["id"])
    assert [v["version_no"] for v in listed["items"]] == [2, 1]      # newest first
    newest = listed["items"][0]
    assert newest["kind"] == "save" and newest["revision"] == 2 and newest["is_current"]
    hero_title = section(saved["spec"], "hero")["title"]
    assert newest["note"] == f"Зміна секції «{hero_title}»"
    assert not listed["items"][1]["is_current"]

    # The same content again (an autosave, a second click): no new version, same revision.
    again = save(client, demo["id"], saved["spec"], 2)
    assert again.status_code == 200 and again.json()["demo"]["revision"] == 2
    assert len(versions(client, demo["id"])["items"]) == 2
    assert detail(client, demo["id"])["versions"] == 2


def test_describe_changes_names_what_changed():
    old = {"design_system": "apple_glass", "sections": [
        {"id": "hero", "type": "hero", "title": "Головний", "visible": True, "order": 1,
         "content": {"title": "A"}},
        {"id": "faq", "type": "faq", "title": "Питання", "visible": True, "order": 2,
         "content": {}}]}
    new = {"design_system": "premium_dark", "sections": [
        {"id": "hero", "type": "hero", "title": "Головний", "visible": True, "order": 1,
         "content": {"title": "B"}}]}
    note = describe_changes(old, new, lambda key: "Premium Dark")
    assert "Premium Dark" in note and "Питання" in note and len(note) <= 200
    assert describe_changes(new, new) == "Збереження змін"      # never an empty line
    assert content_hash({"business": {"id": 1, "name": "X"}}) == \
        content_hash({"business": {"id": 2, "name": "X"}})   # a merge changes only the id


def test_a_version_can_be_previewed_without_changing_anything(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    edit_hero(client, demo["id"], "Нова версія заголовка", 1)
    page = client.get(f"{API}/{demo['id']}/versions/1/preview")
    assert page.status_code == 200
    assert "Нова версія заголовка" not in page.text
    csp = page.headers["content-security-policy"]
    assert "sandbox allow-scripts" in csp and "allow-same-origin" not in csp
    assert page.headers["cache-control"] == "no-store"
    assert "data-ps-edit" not in page.text and "Додайте" not in page.text
    current = client.get(f"{API}/{demo['id']}/versions/2/preview").text
    assert "Нова версія заголовка" in current
    assert client.get(f"{API}/{demo['id']}/versions/99/preview").status_code == 404
    assert detail(client, demo["id"])["revision"] == 2


def test_restore_adds_a_new_version_and_keeps_the_history(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    original = section(detail(client, demo["id"])["site_spec"], "hero")["content"]["title"]
    edit_hero(client, demo["id"], "Друга", 1)
    edit_hero(client, demo["id"], "Третя", 2)

    stale = client.post(f"{API}/{demo['id']}/versions/1/restore", json={"revision": 2})
    assert stale.status_code == 409 and error_code(stale) == "stale_revision"
    assert stale.json()["error"]["details"]["revision"] == 3

    response = client.post(f"{API}/{demo['id']}/versions/1/restore", json={"revision": 3})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True and body["demo"]["revision"] == 4
    assert section(body["spec"], "hero")["content"]["title"] == original
    numbers = [v["version_no"] for v in body["versions"]]
    assert numbers == [4, 3, 2, 1]                     # nothing was deleted
    newest = body["versions"][0]
    assert newest["kind"] == "restore" and newest["restored_from"] == 1
    assert newest["note"] == "Відновлено версію 1" and newest["is_current"]
    assert section(detail(client, demo["id"])["site_spec"], "hero")["content"]["title"] == \
        original

    same = client.post(f"{API}/{demo['id']}/versions/4/restore", json={"revision": 4})
    assert same.status_code == 200 and same.json()["changed"] is False
    assert same.json()["demo"]["revision"] == 4 and len(same.json()["versions"]) == 4
    assert client.post(f"{API}/{demo['id']}/versions/77/restore",
                       json={"revision": 4}).status_code == 404
    assert client.post(f"{API}/{demo['id']}/versions/1/restore",
                       json={"revision": 0}).status_code == 422


def test_history_is_limited_and_unused_hidden_photos_go_with_old_versions(client,
                                                                         monkeypatch):
    monkeypatch.setenv("DEMO_MAX_VERSIONS", "5")
    get_settings.cache_clear()
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    photo = upload(client, demo["id"], png()).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["image"] = photo["id"]
    revision = save(client, demo["id"], spec, 1).json()["demo"]["revision"]   # v2 uses it
    section(spec, "hero")["content"]["image"] = None
    revision = save(client, demo["id"], spec, revision).json()["demo"]["revision"]  # v3

    removed = client.delete(f"{API}/{demo['id']}/assets/{photo['id']}")
    assert removed.status_code == 200 and removed.json() == {"deleted": photo["id"],
                                                             "hidden": True}
    assert client.get(f"{API}/{demo['id']}/assets").json() == []
    stored = get_settings().uploads_dir / str(demo["id"])
    assert len(list(stored.iterdir())) == 1            # kept for version 2
    preview = client.get(f"{API}/{demo['id']}/versions/2/preview").text
    assert f"/assets/{photo['id']}/file" in preview
    assert client.get(f"{API}/{demo['id']}/assets/{photo['id']}/file").status_code == 200

    for number in range(5):
        revision = edit_hero(client, demo["id"], f"Заголовок {number}", revision)[
            "demo"]["revision"]
    listed = versions(client, demo["id"])
    assert listed["limit"] == 5
    assert [v["version_no"] for v in listed["items"]] == [8, 7, 6, 5, 4]
    assert client.get(f"{API}/{demo['id']}/versions/2/preview").status_code == 404
    assert list(stored.iterdir()) == []                # no version needs the photo now
    assert client.get(f"{API}/{demo['id']}/assets/{photo['id']}/file").status_code == 404


def test_an_undo_can_bring_back_a_removed_photo(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    photo = upload(client, demo["id"], png()).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["image"] = photo["id"]
    save(client, demo["id"], spec, 1)
    section(spec, "hero")["content"]["image"] = None
    save(client, demo["id"], spec, 2)
    assert client.delete(f"{API}/{demo['id']}/assets/{photo['id']}").json()["hidden"] is True

    # The editor's undo puts the photo back into the spec: the save shows it again.
    preview = client.post(f"{API}/{demo['id']}/preview", json={"spec": {
        **spec, "sections": [{**s, "content": {**s["content"], "image": photo["id"]}}
                             if s["id"] == "hero" else s for s in spec["sections"]]}})
    assert preview.status_code == 200 and f"/assets/{photo['id']}/file" in preview.json()["html"]
    section(spec, "hero")["content"]["image"] = photo["id"]
    assert save(client, demo["id"], spec, 3).status_code == 200
    assert [a["id"] for a in client.get(f"{API}/{demo['id']}/assets").json()] == [photo["id"]]


def test_a_photo_not_in_any_version_is_deleted_at_once(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    photo = upload(client, demo["id"], png()).json()
    removed = client.delete(f"{API}/{demo['id']}/assets/{photo['id']}")
    assert removed.json() == {"deleted": photo["id"], "hidden": False}
    assert client.get(f"{API}/{demo['id']}/assets/{photo['id']}/file").status_code == 404
    assert client.delete(f"{API}/{demo['id']}/assets/{photo['id']}").status_code == 404


def test_a_demo_without_versions_gets_its_current_state_as_version_1(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    from app.database.session import get_session_factory
    with get_session_factory()() as db:
        db.execute(delete(DemoVersion).where(DemoVersion.demo_site_id == demo["id"]))
        db.commit()
    listed = versions(client, demo["id"])["items"]
    assert len(listed) == 1 and listed[0]["kind"] == "initial" and listed[0]["is_current"]
    assert len(versions(client, demo["id"])["items"]) == 1      # idempotent
    saved = edit_hero(client, demo["id"], "Після", 1)
    assert saved["demo"]["revision"] == 2
    assert [v["version_no"] for v in versions(client, demo["id"])["items"]] == [2, 1]


def test_duplicate_starts_its_own_history(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    edit_hero(client, demo["id"], "Оригінал", 1)
    clone = client.post(f"{API}/{demo['id']}/duplicate", json={}).json()
    items = versions(client, clone["id"])["items"]
    assert len(items) == 1 and items[0]["kind"] == "duplicate" and items[0]["is_current"]
    assert len(versions(client, demo["id"])["items"]) == 2
