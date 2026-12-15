"""Stage 10: client links /p/{token}: create, view, replace, disable, wrong tokens,
what the public page shows (and does not), its images, the address, the logs."""
import logging
import re

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import RedactTokens, redact
from tests.demo_data import create_business, create_demo, detail, png, save, section, upload

API = "/api/demo-studio/demos"


def share(client, demo_id: int, method: str = "post", suffix: str = "") -> dict:
    response = getattr(client, method)(f"{API}/{demo_id}/share{suffix}")
    assert response.status_code == 200, response.text
    return response.json()


def token_of(url: str) -> str:
    return url.rsplit("/p/", 1)[1]


def history_actions(client, lead_id: int) -> list[str]:
    return [e["action"] for e in client.get(f"/api/crm/leads/{lead_id}/history").json()
            if e["entity_type"] == "demo"]


def test_client_link_lifecycle(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    off = share(client, demo["id"], "get")
    assert off["active"] is False and off["url"] is None and off["local_only"] is True

    link = share(client, demo["id"])
    assert link["active"] and link["url"].startswith("http://testserver/p/")
    token = token_of(link["url"])
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)       # 256 random bits, no demo id
    assert link["url"] == f"http://testserver/p/{token}"
    assert share(client, demo["id"])["url"] == link["url"]          # idempotent
    assert share(client, demo["id"], "get")["url"] == link["url"]

    page = client.get(f"/p/{token}")
    assert page.status_code == 200 and "Кав'ярня «Ранок»" in page.text
    headers = page.headers
    assert "sandbox allow-scripts" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert "allow-same-origin" not in headers["content-security-policy"]
    assert headers["x-robots-tag"] == "noindex, nofollow"
    assert headers["cache-control"] == "no-store"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"

    rotated = share(client, demo["id"], suffix="/rotate")
    new_token = token_of(rotated["url"])
    assert new_token != token
    assert client.get(f"/p/{token}").status_code == 404
    assert client.get(f"/p/{new_token}").status_code == 200

    disabled = share(client, demo["id"], "delete")
    assert disabled["active"] is False and disabled["disabled_at"]
    gone = client.get(f"/p/{new_token}")
    assert gone.status_code == 404 and "Посилання недійсне або вимкнене" in gone.text
    assert gone.headers["x-robots-tag"] == "noindex, nofollow"
    again = share(client, demo["id"])                       # a new link, never the old one
    assert token_of(again["url"]) not in (token, new_token)
    assert history_actions(client, lead["id"])[:4] == ["shared", "unshared", "link_rotated",
                                                       "shared"]


@pytest.mark.parametrize("token", ["abc", "a" * 43, "../../etc/passwd", "a" * 43 + "%00",
                                   "<script>alert(1)</script>" + "a" * 30, "a" * 65])
def test_wrong_tokens_get_the_same_404(client, token):
    lead = create_business(client)
    create_demo(client, lead["id"])
    response = client.get(f"/p/{token}")
    assert response.status_code == 404 and "<script>alert" not in response.text
    if "/" not in token:            # a path with "/" is not even the link route
        assert "Посилання недоступне" in response.text


def test_public_page_shows_the_saved_demo_without_crm_data(client):
    lead = create_business(client, email="hello@ranok.ua")
    client.patch(f"/api/crm/leads/{lead['id']}", json={"crm_status": "INTERESTED",
                                                        "priority": "HIGH"})
    client.post(f"/api/crm/leads/{lead['id']}/interactions",
                json={"kind": "NOTE", "text": "Секретна нотатка менеджера"})
    demo = create_demo(client, lead["id"], template="cafe")
    token = token_of(share(client, demo["id"])["url"])
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["title"] = "Незбережена чернетка"
    client.post(f"{API}/{demo['id']}/preview", json={"spec": spec})
    html = client.get(f"/p/{token}").text
    assert "Незбережена чернетка" not in html                   # only the saved version
    for secret in ("Секретна нотатка", "INTERESTED", "crm_status", "priority", "/api/",
                   f"/demos/{demo['id']}", "data-ps-edit", "ps:editstart", "ps-chip", "Додайте"):
        assert secret not in html, secret
    assert save(client, demo["id"], spec, 1).status_code == 200
    assert "Незбережена чернетка" in client.get(f"/p/{token}").text


def test_public_images_are_only_the_ones_the_saved_demo_shows(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"], template="cafe")
    other = create_demo(client, lead["id"], template="cafe")
    shown = upload(client, demo["id"], png(6, 4)).json()
    unused = upload(client, demo["id"], png()).json()
    foreign = upload(client, other["id"], png()).json()
    spec = detail(client, demo["id"])["site_spec"]
    section(spec, "hero")["content"]["image"] = shown["id"]
    assert save(client, demo["id"], spec, 1).status_code == 200
    token = token_of(share(client, demo["id"])["url"])

    html = client.get(f"/p/{token}").text
    assert f'src="{token}/media/{shown["id"]}"' in html
    assert "/assets/" not in html and "/file" not in html
    image = client.get(f"/p/{token}/media/{shown['id']}")
    assert image.status_code == 200 and image.content == png(6, 4)
    assert image.headers["content-type"] == "image/png"
    assert image.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in image.headers["cache-control"]
    for asset_id in (unused["id"], foreign["id"], "abc", "1.png", "99999999999"):
        assert client.get(f"/p/{token}/media/{asset_id}").status_code == 404
    assert client.get(f"/p/{'b' * 43}/media/{shown['id']}").status_code == 404
    share(client, demo["id"], "delete")
    assert client.get(f"/p/{token}/media/{shown['id']}").status_code == 404


def test_public_routes_are_read_only(client):
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    token = token_of(share(client, demo["id"])["url"])
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(f"/p/{token}").status_code == 405
    assert client.get("/openapi.json").json()["paths"].get("/p/{token}") is None


def test_link_uses_public_base_url(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://demo.example.com/studio/")
    get_settings.cache_clear()
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    link = share(client, demo["id"])
    assert link["url"].startswith("https://demo.example.com/studio/p/")
    assert link["external"] is True and link["local_only"] is False
    page = client.get(f"/p/{token_of(link['url'])}")
    assert "https://demo.example.com" in page.headers["content-security-policy"]


@pytest.mark.parametrize("value", ["ftp://example.com", "https://user@example.com",
                                   "https://example.com/?a=1", "https://example.com/#x",
                                   "example.com", "javascript:alert(1)"])
def test_public_base_url_is_validated(value):
    with pytest.raises(ValidationError):
        Settings(public_base_url=value)


def test_public_base_url_accepts_plain_addresses():
    assert Settings(public_base_url="").public_base_url is None
    assert Settings(public_base_url="https://x.trycloudflare.com/").public_base_url == \
        "https://x.trycloudflare.com"


def test_tokens_never_reach_the_logs(client, caplog):
    lead = create_business(client)
    demo = create_demo(client, lead["id"])
    token = token_of(share(client, demo["id"])["url"])
    caplog.set_level(logging.INFO)
    client.get(f"/p/{token}")
    client.get(f"/p/{token}/media/1")
    log_file = get_settings().effective_log_dir / "app.log"
    written = log_file.read_text(encoding="utf-8") if log_file.exists() else ""
    app_records = "\n".join(r.getMessage() for r in caplog.records
                             if not r.name.startswith("httpx"))   # httpx = the test client
    assert "GET /p/*** -> 200" in app_records
    assert token not in app_records and token not in written
    assert redact(f'"GET /p/{token}/media/3 HTTP/1.1" 200') == '"GET /p/***/media/3 HTTP/1.1" 200'
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1,
                               '%s - "%s %s HTTP/%s" %d', ("1.2.3.4", "GET", f"/p/{token}",
                                                           "1.1", 200), None)
    assert RedactTokens().filter(record) and token not in record.getMessage()
    # uvicorn's access formatter unpacks the arguments: their shape must stay.
    from uvicorn.logging import AccessFormatter
    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s',
                           use_colors=False).format(record)
    assert line == '1.2.3.4 - "GET /p/*** HTTP/1.1" 200 OK'
