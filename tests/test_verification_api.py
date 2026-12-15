"""/api/verification/*: lists, detail, history, manual decisions, jobs, contact collection.

Network is faked (FakeWeb / FakeResolver); the collector factory is patched.
"""
import httpx
import pytest

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.models import Job
from app.models.verification import WebsiteStatus
from app.services.contacts import factory as contacts_factory
from app.workers import queue
from tests.verification_fakes import FakeResolver, FakeWeb
from tests.verification_jobs_data import add_business, fake_handler, kava_site, run_claimed

ORIGINAL_BUILD = contacts_factory.build_collector


@pytest.fixture()
def web():
    return FakeWeb()


@pytest.fixture()
def dns():
    return FakeResolver()


@pytest.fixture()
def fake_collector(monkeypatch, web, dns):
    def build(settings=None, **_kwargs):
        return ORIGINAL_BUILD(settings, transport=web.transport, resolver=dns,
                              sleep=lambda s: None)
    monkeypatch.setattr(contacts_factory, "build_collector", build)


@pytest.fixture()
def session(client):
    """A separate session next to the TestClient (the app owns the engine)."""
    with get_session_factory()() as db:
        yield db


def test_list_filters_and_rows(client, session):
    discovery = queue.create_job(session, job_type="DISCOVERY", payload={}, title="search")
    found = add_business(session, tags={"website": "https://kava.ua"},
                         status=WebsiteStatus.WEBSITE_FOUND, selected="https://kava.ua/",
                         job_id=discovery.id)
    plain = add_business(session, "Шиномонтаж «Колесо»", phone="+380501112233")
    gone = add_business(session, "Пекарня Хліб")
    gone.is_deleted = True
    session.commit()

    body = client.get("/api/verification/businesses").json()
    assert body["total"] == 2 and [i["id"] for i in body["items"]] == [found.id, plain.id]
    row = body["items"][0]
    assert row["website_status"] == "WEBSITE_FOUND" and row["selected_url"] == "https://kava.ua/"
    assert row["contacts_count"] == 1 and row["main_contact"]["value"] == "+380671234567"
    assert row["last_reason"] is None  # the seeded check is not finished

    def ids(**params):
        return [i["id"] for i in client.get("/api/verification/businesses",
                                            params=params).json()["items"]]
    assert ids(status="UNCHECKED") == [plain.id]
    assert ids(status="WEBSITE_FOUND") == [found.id]
    assert ids(q="КОЛЕСО") == [plain.id]  # Cyrillic, case-insensitive, quotes ignored
    assert ids(q="100%_") == []
    assert ids(job_id=discovery.id) == [found.id]
    assert ids(limit=1, offset=1) == [plain.id]
    assert client.get("/api/verification/businesses?status=BAD").status_code == 422

    all_ids = client.get("/api/verification/businesses/ids?status=UNCHECKED").json()
    assert all_ids == {"ids": [plain.id], "total": 1, "truncated": False}


def test_detail_and_not_found(client, session):
    kept = add_business(session, tags={"website": "https://kava.ua"})
    twin = add_business(session)
    twin.merged_into_id = kept.id
    session.commit()

    detail = client.get(f"/api/verification/businesses/{kept.id}").json()
    assert detail["name"] == "Кава на розі" and detail["status_is_manual"] is False
    assert detail["source_urls"] == [f"https://www.openstreetmap.org/node/{kept.id}"]
    assert [(c["type"], c["source"], c["is_primary"]) for c in detail["contacts"]] == \
        [("PHONE", "osm", True)]
    assert client.get("/api/verification/businesses/999999").status_code == 404
    merged = client.get(f"/api/verification/businesses/{twin.id}")
    assert merged.status_code == 404
    assert merged.json()["error"]["details"] == {"merged_into_id": kept.id}
    assert client.get("/api/verification/checks/999999").status_code == 404


def test_manual_decisions(client, session):
    business = add_business(session, tags={"website": "https://kava.ua"})
    url = f"/api/verification/businesses/{business.id}/manual"

    response = client.post(url, json={"decision": "NO_WEBSITE", "note": "  Дзвонили  "})
    assert response.status_code == 200
    body = response.json()
    assert body["website_status"] == "MANUAL_CONFIRMED_NO_WEBSITE" and body["status_is_manual"]
    assert body["website_confidence"] == 1.0 and body["last_triggered_by"] == "MANUAL"
    assert body["website_url"] == "https://kava.ua"  # the source value stays

    assert client.post(url, json={"decision": "HAS_WEBSITE"}).status_code == 422
    assert client.post(url, json={"decision": "HAS_WEBSITE", "url": "ftp://kava.ua"}) \
        .status_code == 422
    social = client.post(url, json={"decision": "HAS_WEBSITE",
                                    "url": "https://www.instagram.com/kava.lviv"})
    assert social.status_code == 422 and "соцмережі" in social.json()["error"]["message"]

    for unsafe in ("http://127.0.0.1/admin", "http://localhost:8000", "https://kava.ua:22",
                   "http://10.0.0.5"):
        blocked = client.post(url, json={"decision": "HAS_WEBSITE", "url": unsafe})
        assert blocked.status_code == 422, unsafe  # schema or SSRF rules
    blocked = client.post(url, json={"decision": "HAS_WEBSITE", "url": "https://kava.ua:22"})
    assert "не можна використати" in blocked.json()["error"]["message"]

    body = client.post(url, json={"decision": "HAS_WEBSITE", "url": "kava-vn.com.ua"}).json()
    assert body["website_status"] == "WEBSITE_FOUND" and not body["status_is_manual"]
    assert body["selected_url"] == "https://kava-vn.com.ua"

    history = client.get(f"/api/verification/businesses/{business.id}/checks").json()
    assert history["total"] == 2
    assert [c["triggered_by"] for c in history["items"]] == ["MANUAL", "MANUAL"]
    detail = client.get(f"/api/verification/checks/{history['items'][1]['id']}").json()
    assert detail["reason"] == "Вручну: власного сайту немає. Нотатка: Дзвонили"
    assert [(e["step"], e["snippet"]) for e in detail["evidence"]] == [("MANUAL", "Дзвонили")]
    assert client.post("/api/verification/businesses/999999/manual",
                       json={"decision": "NO_WEBSITE"}).status_code == 404


@pytest.mark.parametrize("body", [
    {"business_ids": []}, {"business_ids": [0]}, {"business_ids": "1"}, {},
])
def test_job_request_validation(client, body):
    assert client.post("/api/verification/jobs", json=body).status_code == 422


def test_job_lifecycle_through_the_api(client, session, web, dns):
    kava_site(web, dns)
    business = add_business(session, tags={"website": "https://kava.ua"})
    other = queue.create_job(session, job_type="DISCOVERY", payload={}, title="search")
    queue.request_cancel(session, other.id)

    unknown = client.post("/api/verification/jobs", json={"business_ids": [business.id, 999999]})
    assert unknown.status_code == 422
    assert unknown.json()["error"]["details"] == {"business_ids": [999999]}

    response = client.post("/api/verification/jobs",
                           json={"business_ids": [business.id, business.id]})
    assert response.status_code == 201
    job = response.json()
    assert (job["type"], job["status"], job["progress_total"], job["stats"]) == \
        ("VERIFICATION", "QUEUED", 1, {})
    listed = client.get("/api/verification/jobs").json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == job["id"]  # discovery not listed

    # Job state, events and controls are the shared job routes (no duplicates).
    assert client.post(f"/api/discovery/jobs/{job['id']}/pause").json()["status"] == "PAUSED"
    assert client.post(f"/api/discovery/jobs/{job['id']}/resume").json()["status"] == "QUEUED"
    assert run_claimed(job["id"], fake_handler(web, dns)) == "COMPLETED"

    done = client.get("/api/verification/jobs?status=COMPLETED").json()["items"][0]
    assert done["found_count"] == 1 and done["stats"]["WEBSITE_FOUND"] == 1
    assert done["stats"]["contacts_added"] == 5
    events = client.get(f"/api/discovery/jobs/{job['id']}/events").json()
    assert any("сайт знайдено" in e["message"] for e in events)

    row = client.get(f"/api/verification/businesses/{business.id}").json()
    assert row["website_status"] == "WEBSITE_FOUND" and row["selected_url"] == "https://kava.ua/"
    assert row["last_triggered_by"] == "AUTO" and row["contacts_count"] == 6
    check_id = client.get(f"/api/verification/businesses/{business.id}/checks") \
        .json()["items"][0]["id"]
    detail = client.get(f"/api/verification/checks/{check_id}").json()
    assert detail["job_id"] == job["id"]
    assert any(e["step"] == "DOMAIN_PROBE" and e["http_status"] == 200 for e in detail["evidence"])


def test_collect_contacts_endpoint(client, session, web, dns, fake_collector):
    kava_site(web, dns)
    business = add_business(session, tags={"contact:instagram": "kava.lviv"},
                            status=WebsiteStatus.WEBSITE_FOUND, selected="https://kava.ua/")
    url = f"/api/verification/businesses/{business.id}/contacts/collect"

    first = client.post(url).json()
    assert first["site_url"] == "https://kava.ua/" and first["errors"] == []
    # The phone in the page text is the one already stored from OSM.
    assert (first["added"], first["known"]) == (5, 1)
    assert first["added_by_source"] == {"osm": 1, "website": 4}
    assert [p["url"] for p in first["pages"]] == ["https://kava.ua/", "https://kava.ua/kontakty"]
    assert len(first["contacts"]) == 6 and first["contacts"][0]["type"] == "PHONE"

    again = client.post(url).json()  # idempotent
    assert (again["added"], again["known"]) == (0, 6) and len(again["contacts"]) == 6
    assert "www.instagram.com" not in web.hosts_requested()


def test_collect_skips_unconfirmed_site(client, session, web, dns, fake_collector):
    kava_site(web, dns)
    business = add_business(session, tags={"website": "https://kava.ua", "email": "Info@Kava.ua"},
                            status=WebsiteStatus.UNCERTAIN)
    body = client.post(f"/api/verification/businesses/{business.id}/contacts/collect").json()
    assert body["site_url"] is None and "UNCERTAIN" in body["site_skipped_reason"]
    assert body["added_by_source"] == {"osm": 1} and body["requests_made"] == 0
    assert web.requests == []


def test_collect_with_unreachable_site(client, session, web, dns, fake_collector):
    dns.add("kava.ua")

    def refuse(request):
        raise httpx.ConnectError("connection refused")
    web.route("kava.ua", "/robots.txt", refuse)
    web.route("kava.ua", "/", refuse)
    business = add_business(session, tags={"contact:telegram": "kava_vn"},
                            status=WebsiteStatus.WEBSITE_FOUND, selected="https://kava.ua/")
    response = client.post(f"/api/verification/businesses/{business.id}/contacts/collect")
    assert response.status_code == 200
    body = response.json()
    assert body["errors"] and "з'єднання" in body["errors"][0]
    assert body["added_by_source"] == {"osm": 1}  # stored sources are still collected
    assert client.post("/api/verification/businesses/999999/contacts/collect").status_code == 404


def test_collect_with_private_address_is_blocked(client, session, web, dns, fake_collector):
    dns.add("intranet.kava.ua", ["10.0.0.5"])
    business = add_business(session, status=WebsiteStatus.WEBSITE_FOUND,
                            selected="https://intranet.kava.ua/")
    body = client.post(f"/api/verification/businesses/{business.id}/contacts/collect").json()
    assert body["errors"] and web.requests == []


def test_registered_handler_uses_settings_factories(client, session, monkeypatch):
    """default_handlers() runs VERIFICATION jobs with build_engine / build_collector."""
    from app.services.verification import orchestrator
    from app.services.verification.factory import build_engine
    from app.workers.registry import default_handlers
    from app.workers.runner import run_job

    web, dns = FakeWeb(), FakeResolver()
    kava_site(web, dns)
    built = []

    def engine(settings=None, **_kwargs):
        built.append(settings)
        return build_engine(settings, transport=web.transport, resolver=dns, sleep=lambda s: None)

    def collector(settings=None, **_kwargs):
        built.append(settings)
        return ORIGINAL_BUILD(settings, transport=web.transport, resolver=dns,
                              sleep=lambda s: None)

    monkeypatch.setattr(orchestrator, "build_engine", engine)
    monkeypatch.setattr(orchestrator, "build_collector", collector)
    business = add_business(session, tags={"website": "https://kava.ua"})
    response = client.post("/api/verification/jobs", json={"business_ids": [business.id]})
    job_id = response.json()["id"]
    assert queue.claim_next(session) == job_id
    assert run_job(get_session_factory(), job_id, default_handlers(), get_settings()) == "COMPLETED"
    session.expire_all()
    assert session.get(Job, job_id).found_count == 1
    assert len(built) == 2 and all(item is get_settings() for item in built)
