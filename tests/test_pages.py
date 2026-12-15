from html import escape

import pytest
from fastapi.testclient import TestClient

from app.core.navigation import NAV_ITEMS
from app.main import create_app


@pytest.mark.parametrize("item", NAV_ITEMS, ids=lambda item: item.key)
def test_every_navigation_page_opens(client, item):
    response = client.get(item.path)
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert f"<h1>{escape(item.label)}</h1>" in response.text


@pytest.mark.parametrize("item", NAV_ITEMS, ids=lambda item: item.key)
def test_current_page_is_marked_in_navigation(client, item):
    text = client.get(item.path).text
    assert text.count('aria-current="page"') == 1


def test_no_placeholder_pages_remain(client):
    page = client.get("/demo-studio").text
    assert 'id="ds-root"' in page and "/static/js/demo-studio.js" in page
    assert "Етапі 9" not in page


def test_leads_database_is_a_real_page(client):
    text = client.get("/leads").text
    for marker in ('id="ld-filters"', 'id="ld-funnel"', 'id="crm-meta"', 'id="ld-add-open"',
                   "/static/js/leads.js", "/static/js/crm-common.js", "/static/css/crm.css",
                   'href="/leads/agenda"'):
        assert marker in text, marker
    assert "Етапі 7" not in text


def test_lead_card_and_agenda_pages(client):
    card = client.get("/leads/42").text  # the page loads the lead itself (404 is shown there)
    assert 'data-business-id="42"' in card
    assert "/static/js/lead-card.js" in card
    agenda = client.get("/leads/agenda").text
    assert 'id="ag-list"' in agenda and "/static/js/agenda.js" in agenda
    assert agenda.count('aria-current="page"') == 1
    assert client.get("/leads/not-a-number").status_code == 422


def test_crm_meta_is_safe_json(client):
    import json
    import re

    created = client.post("/api/categories",
                          json={"name_uk": "Кава </script><b>", "slug": "kava-x"})
    assert created.status_code == 201, created.text
    text = client.get("/leads").text
    raw = re.search(r'<script type="application/json" id="crm-meta">(.*?)</script>', text,
                    re.S).group(1)
    meta = json.loads(raw)
    assert [s["key"] for s in meta["statuses"]][0] == "NEW"
    assert {p["key"] for p in meta["priorities"]} == {"LOW", "MEDIUM", "HIGH", "URGENT"}
    assert "</script><b>" not in raw
    assert "Кава </script><b>" in [c["name"] for c in meta["categories"]]


def test_verification_is_a_real_page(client):
    text = client.get("/verification").text
    for marker in ('id="vf-rows"', 'id="vf-start"', 'id="vf-jobs"', 'id="vf-d-manual"',
                   'id="vf-d-collect"', "/static/js/verification.js"):
        assert marker in text, marker
    assert "Етапі 6" not in text


def test_lead_finder_is_a_real_page(client):
    text = client.get("/lead-finder").text
    assert 'id="lf-picker"' in text
    assert 'id="lf-jobs"' in text
    assert "Етапі 5" not in text


def test_static_assets_are_served(client):
    for path in (
        "/static/css/tokens.css",
        "/static/css/app.css",
        "/static/js/app.js",
        "/static/js/dashboard.js",
        "/static/js/settings.js",
        "/static/js/verification.js",
        "/static/css/verification.css",
        "/static/css/crm.css",
        "/static/js/crm-common.js",
        "/static/js/leads.js",
        "/static/js/lead-card.js",
        "/static/js/agenda.js",
    ):
        assert client.get(path).status_code == 200, path


def test_pages_render_without_migrations(env):
    with TestClient(create_app()) as test_client:
        assert test_client.get("/").status_code == 200
        assert test_client.get("/settings").status_code == 200
        assert test_client.get("/leads").status_code == 200
        assert test_client.get("/leads/agenda").status_code == 200


def test_animations_setting_is_reflected_in_pages(client):
    assert 'data-animations="on"' in client.get("/").text
    client.put("/api/settings/ui", json={"animations": False})
    assert 'data-animations="off"' in client.get("/").text


