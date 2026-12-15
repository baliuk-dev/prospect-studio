"""Stage 12.1 (2.0.1): one correct demo link for the client.

{{demo_link}}, the pre-contact brief and the proposal (editor, PDF) give the same link:
the published page when the public address is set, else the app's /p/ link only with
PUBLIC_BASE_URL. A link that opens only on this computer is never put into a message."""
import pytest

from app.core.config import get_settings
from app.services.publishing.client_link import is_local
from tests.crm_data import set_status
from tests.demo_data import create_business, create_demo

PROFILE = {"name": "Олена", "phone": "+380 50 321 54 76"}
TUNNEL = "https://kava-demo.trycloudflare.com"


def setup_lead(client, name="Кава на Ринку"):
    assert client.put("/api/comms/profile", json=PROFILE).status_code == 200
    lead = create_business(client, name)
    body = {"name": "Демо", "channel": "ANY", "body": "Ось демо: {{demo_link}}"}
    template = client.post("/api/comms/templates", json=body)
    assert template.status_code == 201, template.text
    return lead, template.json()


def compose(client, lead, template):
    response = client.get(f"/api/crm/leads/{lead['id']}/compose",
                          params={"channel": "VIBER", "template_id": template["id"]})
    assert response.status_code == 200, response.text
    return response.json()


def brief_demo(client, lead):
    response = client.get(f"/api/crm/leads/{lead['id']}/brief")
    assert response.status_code == 200, response.text
    return response.json()


def publish(client, demo_id):
    response = client.post(f"/api/demo-studio/demos/{demo_id}/publication", json={})
    assert response.status_code == 200, response.text
    return response.json()


def set_tunnel(client, value=TUNNEL):
    response = client.put("/api/publishing/settings", json={"base_url": value})
    assert response.status_code == 200, response.text


def proposal_demo(client, lead, demo):
    created = client.post("/api/proposals", json={"business_id": lead["id"],
                                                  "demo_site_id": demo["id"]})
    assert created.status_code == 201, created.text
    return created.json()["demo"]


@pytest.mark.parametrize("url, local", [
    ("http://127.0.0.1:8790/d/x/", True), ("http://localhost:8000/p/x", True),
    ("http://0.0.0.0:8790/d/x/", True), ("http://[::1]:8790/d/x/", True),
    ("http://app.localhost/d/x/", True), ("http://127.5.4.3/d/x/", True), (None, True),
    ("", True), ("https://kava-demo.trycloudflare.com/d/x/", False),
    ("http://192.168.1.20:8790/d/x/", False), ("https://demo.example.com/studio/p/x", False),
])
def test_local_addresses_are_recognised(url, local):
    assert is_local(url) is local


def test_no_demo_gives_no_link_and_says_what_to_do(client):
    lead, template = setup_lead(client)
    out = compose(client, lead, template)
    assert out["ready"] is False and out["text"] is None and out["links"] == []
    missing = out["missing"][0]
    assert missing["key"] == "demo_link" and "Створи демо-сайт" in missing["hint"]
    assert out["client_link"]["state"] == "no_demo"
    assert brief_demo(client, lead)["demo"] is None


def test_demo_without_publication_is_not_a_client_link(client):
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    out = compose(client, lead, template)
    assert out["ready"] is False
    assert out["client_link"]["state"] == "not_published"
    assert out["client_link"]["demo_id"] == demo["id"]
    assert "«Опублікувати»" in out["missing"][0]["hint"]
    brief = brief_demo(client, lead)
    assert brief["demo"]["share_url"] is None
    assert "Демо-сайт є, але ще не опублікований для клієнта" in brief["talking_points"]


def test_local_share_link_is_never_put_into_a_message(client):
    """Without PUBLIC_BASE_URL the app's /p/ link opens only on this computer (2.0.0 put
    http://127.0.0.1:8000/p/... into the message silently)."""
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    share = client.post(f"/api/demo-studio/demos/{demo['id']}/share")
    assert share.status_code == 200 and share.json()["local_only"] is True
    out = compose(client, lead, template)
    assert out["ready"] is False and out["text"] is None
    link = out["client_link"]
    assert link["state"] == "local_only" and link["url"] is None
    assert link["local_url"] == share.json()["url"]
    assert "лише на цьому комп'ютері" in out["missing"][0]["hint"]
    assert "127.0.0.1" not in out["preview"] and "/p/" not in out["preview"]
    brief = brief_demo(client, lead)
    assert brief["demo"]["share_url"] is None and brief["demo"]["link"]["state"] == "local_only"
    assert not any("готовий" in point for point in brief["talking_points"])
    assert proposal_demo(client, lead, demo)["share_url"] is None


def test_share_link_with_public_base_url_is_used(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://studio.example.com/")
    get_settings.cache_clear()
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    url = client.post(f"/api/demo-studio/demos/{demo['id']}/share").json()["url"]
    assert url.startswith("https://studio.example.com/p/")
    out = compose(client, lead, template)
    assert out["ready"] is True and out["text"] == f"Ось демо: {url}"
    assert out["client_link"]["kind"] == "share"
    assert brief_demo(client, lead)["demo"]["share_url"] == url
    assert proposal_demo(client, lead, demo)["share_url"] == url


def test_loopback_public_base_url_is_still_local(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000")
    get_settings.cache_clear()
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    client.post(f"/api/demo-studio/demos/{demo['id']}/share")
    out = compose(client, lead, template)
    assert out["ready"] is False and out["client_link"]["state"] == "local_only"


def test_publication_without_public_address_asks_for_the_address(client):
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    page = publish(client, demo["id"])
    assert page["url"].startswith("http://127.0.0.1:")
    out = compose(client, lead, template)
    assert out["ready"] is False
    link = out["client_link"]
    assert link["state"] == "local_only" and link["local_url"] == page["url"]
    assert "Публічні сторінки й відгуки" in link["hint"]
    assert out["missing"][0]["hint"] == link["hint"]


def test_publication_is_the_one_link_everywhere(client, monkeypatch):
    """The published page wins over the app's own /p/ link (even with PUBLIC_BASE_URL);
    compose, the logged message, the template check, the brief and the proposal agree."""
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://studio.example.com/")
    get_settings.cache_clear()
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    client.post(f"/api/demo-studio/demos/{demo['id']}/share")
    set_tunnel(client)
    page = publish(client, demo["id"])
    assert page["url"].startswith(TUNNEL + "/d/")
    out = compose(client, lead, template)
    assert out["ready"] is True and out["text"] == f"Ось демо: {page['url']}"
    link = out["client_link"]
    assert link["kind"] == "publication" and link["outdated"] is False
    assert link["label"] == "Публічна сторінка" and link["demo_id"] == demo["id"]
    check = client.post("/api/comms/templates/check",
                        json={"body": template["body"], "business_id": lead["id"]}).json()
    assert check["preview"] == out["text"] and check["client_link"]["url"] == page["url"]
    brief = brief_demo(client, lead)
    assert brief["demo"]["share_url"] == page["url"]
    assert any("Демо-сайт готовий" in point for point in brief["talking_points"])
    assert proposal_demo(client, lead, demo)["share_url"] == page["url"]
    logged = client.post(f"/api/crm/leads/{lead['id']}/outreach",
                         json={"channel": "VIBER", "outcome": "SENT",
                               "template_id": template["id"]})
    assert logged.status_code == 201, logged.text
    assert page["url"] in logged.json()["interaction"]["text"]
    printed = client.get(f"/proposals/{client.get('/api/proposals').json()['items'][0]['id']}"
                         "/print")
    assert printed.status_code == 200 and page["url"] in printed.text
    assert "/p/" not in printed.text.split("pp-demo", 1)[-1].split("</section>", 1)[0]


def test_outdated_publication_is_flagged(client):
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    publish(client, demo["id"])
    detail = client.get(f"/api/demo-studio/demos/{demo['id']}").json()
    spec = detail["site_spec"]
    spec["meta"]["title"] = "Новий заголовок"
    saved = client.put(f"/api/demo-studio/demos/{demo['id']}/spec",
                       json={"spec": spec, "revision": detail["revision"]})
    assert saved.status_code == 200, saved.text
    out = compose(client, lead, template)
    assert out["ready"] is True  # the page still works: the link is given, with a warning
    assert out["client_link"]["outdated"] is True and "Онови публікацію" in \
        out["client_link"]["hint"]
    brief = brief_demo(client, lead)
    assert brief["demo"]["link"]["outdated"] is True
    assert any("змінено після публікації" in point for point in brief["talking_points"])
    publish(client, demo["id"])
    assert compose(client, lead, template)["client_link"]["outdated"] is False


def test_unpublished_page_is_not_offered(client):
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    publish(client, demo["id"])
    assert compose(client, lead, template)["ready"] is True
    gone = client.delete(f"/api/demo-studio/demos/{demo['id']}/publication")
    assert gone.status_code == 200
    out = compose(client, lead, template)
    assert out["ready"] is False and out["client_link"]["state"] == "not_published"


def test_public_demo_base_url_on_this_computer_is_local(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO_BASE_URL", "http://localhost:8790")
    get_settings.cache_clear()
    lead, template = setup_lead(client)
    demo = create_demo(client, lead["id"])
    publish(client, demo["id"])
    assert compose(client, lead, template)["client_link"]["state"] == "local_only"


def test_latest_published_demo_of_the_lead_is_used(client):
    lead, template = setup_lead(client)
    first = create_demo(client, lead["id"])
    second = create_demo(client, lead["id"], design="premium_dark")
    set_tunnel(client)
    publish(client, first["id"])
    newest = publish(client, second["id"])
    out = compose(client, lead, template)
    assert out["client_link"]["demo_id"] == second["id"]
    assert out["text"].endswith(newest["url"])


def test_template_check_without_lead_uses_the_sample(client):
    check = client.post("/api/comms/templates/check",
                        json={"body": "Демо: {{demo_link}}"}).json()
    assert check["sample"] is True and check["client_link"] is None
    assert "https://demo.example/d/" in check["preview"]


def test_do_not_contact_still_blocks_compose(client):
    lead, template = setup_lead(client)
    set_status(client, lead["id"], "DO_NOT_CONTACT")
    response = client.get(f"/api/crm/leads/{lead['id']}/compose",
                          params={"channel": "VIBER", "template_id": template["id"]})
    assert response.status_code == 409
