def test_geography_page(client):
    response = client.get("/settings/geography")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert 'id="geo-import-form"' in response.text
    # UX sandbox: the test block «Вибір місця пошуку» is no longer on this page; the picker
    # itself stays in Lead Finder (test_pages: id="lf-picker").
    assert 'id="geo-picker"' not in response.text


def test_categories_page(client):
    response = client.get("/settings/categories")
    assert response.status_code == 200
    assert 'id="cat-list"' in response.text
    assert 'id="cat-dialog"' in response.text


def test_settings_tabs_link_to_the_new_pages(client):
    text = client.get("/settings").text
    assert "/settings/geography" in text
    assert "/settings/categories" in text


def test_only_one_current_page_marker_on_sub_pages(client):
    for path in ("/settings", "/settings/geography", "/settings/categories"):
        text = client.get(path).text
        assert text.count('aria-current="page"') == 1, path  # the sidebar item
        assert text.count('aria-current="true"') == 1, path  # the active tab


def test_new_static_assets_are_served(client):
    for path in (
        "/static/css/pages.css",
        "/static/js/dom.js",
        "/static/js/geo-picker.js",
        "/static/js/geography.js",
        "/static/js/categories.js",
    ):
        assert client.get(path).status_code == 200, path


def test_pages_render_without_migrations(env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        assert test_client.get("/settings/geography").status_code == 200
        assert test_client.get("/settings/categories").status_code == 200

