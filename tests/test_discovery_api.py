import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import get_session_factory
from app.models import Category
from tests.discovery_data import FakeSource, make_geography, raw, run_claimed


@pytest.fixture()
def setup(client):
    factory = get_session_factory()
    with factory() as db:
        places = make_geography(db)
        cats = {c.slug: c.id for c in db.scalars(select(Category))}
        ids = {k: p.id for k, p in places.items()}
    return client, ids, cats


def start(client, ids, cats, **body):
    payload = {"place_ids": [ids["lviv"]], "category_ids": [cats["cafe"]], **body}
    return client.post("/api/discovery/jobs", json=payload)


def test_create_and_read_job(setup):
    client, ids, cats = setup
    response = start(client, ids, cats)
    assert response.status_code == 201
    job = response.json()
    assert job["status"] == "QUEUED"
    assert job["progress_total"] == 1
    assert job["can_pause"] and job["can_cancel"] and not job["can_resume"]
    assert client.get(f"/api/discovery/jobs/{job['id']}").json()["id"] == job["id"]
    listed = client.get("/api/discovery/jobs").json()
    assert listed["total"] == 1
    events = client.get(f"/api/discovery/jobs/{job['id']}/events").json()
    assert events[0]["message"] == "Завдання додано в чергу"


@pytest.mark.parametrize(
    "body",
    [
        {"place_ids": [], "category_ids": [1]},
        {"place_ids": [1], "category_ids": []},
        {"place_ids": [0], "category_ids": [1]},
    ],
)
def test_invalid_requests(client, body):
    assert client.post("/api/discovery/jobs", json=body).status_code == 422


def test_unknown_place_or_inactive_category(setup):
    client, ids, cats = setup
    assert start(client, ids, cats, place_ids=[999999]).status_code == 422
    assert start(client, ids, cats, place_ids=[ids["oblast"]]).status_code == 422  # not searchable
    client.patch(f"/api/categories/{cats['cafe']}", json={"is_active": False})
    assert start(client, ids, cats).status_code == 422


def test_category_without_tags_is_rejected(setup):
    client, ids, cats = setup
    response = start(client, ids, cats, category_ids=[cats["other-services"]])
    assert response.status_code == 422
    assert "тегів" in response.json()["error"]["message"]


def test_too_many_units(setup, monkeypatch):
    client, ids, cats = setup
    monkeypatch.setenv("DISCOVERY_MAX_UNITS", "1")
    get_settings.cache_clear()
    response = start(client, ids, cats, place_ids=[ids["lviv"], ids["yavoriv"]])
    assert response.status_code == 422


def test_control_endpoints(setup):
    client, ids, cats = setup
    job_id = start(client, ids, cats).json()["id"]
    assert client.post(f"/api/discovery/jobs/{job_id}/pause").json()["status"] == "PAUSED"
    assert client.post(f"/api/discovery/jobs/{job_id}/resume").json()["status"] == "QUEUED"
    assert client.post(f"/api/discovery/jobs/{job_id}/cancel").json()["status"] == "CANCELLED"
    response = client.post(f"/api/discovery/jobs/{job_id}/resume")
    assert response.status_code == 409
    assert client.post("/api/discovery/jobs/999/pause").status_code == 404


def test_results_and_duplicates(setup):
    client, ids, cats = setup
    job_id = start(client, ids, cats).json()["id"]
    source = FakeSource({("Львів", "cafe"): [
        raw(1, "Барбер", phone="067 123 45 67", website="https://barber.ua"),
        raw(2, "Барбер", lat=49.84005),
        raw(3, "Кава", lat=49.9),
    ]})
    assert run_claimed(job_id, source) == "COMPLETED"

    data = client.get(f"/api/discovery/jobs/{job_id}/businesses").json()
    assert data["total"] == 3
    first = next(item for item in data["items"] if item["contacts"])
    assert first["contacts"][0] == {"type": "PHONE", "value": "+380671234567", "is_primary": True}
    assert first["website_url"] == "https://barber.ua"
    assert first["source_urls"] == ["https://www.openstreetmap.org/node/1"]
    assert first["category_name"] == "Кафе"
    assert first["city_name"] == "Львів"
    assert first["region_name"] == "Львівська"

    dups = client.get("/api/discovery/duplicates").json()
    assert dups["total"] == 1
    pair = dups["items"][0]
    keep = pair["business_b"]["id"]
    response = client.post(f"/api/discovery/duplicates/{pair['id']}/merge", json={"keep_id": keep})
    assert response.json() == {"status": "MERGED", "kept_business_id": keep}
    assert client.get(f"/api/discovery/jobs/{job_id}/businesses").json()["total"] == 2
    assert client.get("/api/discovery/duplicates").json()["total"] == 0
    assert client.post(f"/api/discovery/duplicates/{pair['id']}/reject").status_code == 409


def test_category_in_use_cannot_be_deleted(setup):
    client, ids, cats = setup
    custom = client.post("/api/categories", json={
        "name_uk": "Квіти", "tags": [{"source": "osm", "key": "shop", "value": "florist"}],
    }).json()
    job_id = start(client, ids, cats, category_ids=[custom["id"]]).json()["id"]
    run_claimed(job_id, FakeSource({("Львів", "florist"): [raw(1, "Троянда")]}))
    response = client.delete(f"/api/categories/{custom['id']}")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "category_in_use"


def test_lead_finder_assets(client):
    assert client.get("/static/js/lead-finder.js").status_code == 200
    assert client.get("/static/css/lead-finder.css").status_code == 200

