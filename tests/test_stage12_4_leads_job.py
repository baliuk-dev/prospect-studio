"""Stage 12.4 (2.2.0): «Відкрити знайдені в Leads» — the leads list filtered by one search.

Only the leads that search found (its sources), each once, without deleted or merged-away
leads; the same filter works for ids, saved views and the report description.
No network anywhere."""
from sqlalchemy import update

from app.database.session import get_session_factory
from app.models import Business, BusinessSource
from app.workers import queue
from tests.crm_data import create_lead, set_status
from tests.verification_jobs_data import add_business


def make_jobs():
    with get_session_factory()() as db:
        first = queue.create_job(db, job_type="DISCOVERY", payload={}, title="Кав'ярні Львова")
        second = queue.create_job(db, job_type="DISCOVERY", payload={}, title="Перукарні")
        a = add_business(db, "Аромат", job_id=first.id, phone="+380501000001")
        b = add_business(db, "Бариста", job_id=first.id, phone="+380501000002")
        c = add_business(db, "Віденська", job_id=second.id, phone="+380501000003")
        # «Бариста» was found by the second search too: one lead, two sources
        db.add(BusinessSource(business_id=b.id, source="osm", source_id="way/77",
                              job_id=second.id, raw={}))
        db.commit()
        return first.id, second.id, a.id, b.id, c.id


def listed(client, **params):
    response = client.get("/api/crm/leads", params={"limit": 200, **params})
    assert response.status_code == 200, response.text
    body = response.json()
    return [item["id"] for item in body["items"]], body["total"]


def test_only_the_leads_of_that_search_each_once(client):
    first, second, a, b, c = make_jobs()
    manual = create_lead(client, "Додана вручну")["id"]
    ids, total = listed(client, job_id=first)
    assert sorted(ids) == sorted([a, b]) and total == 2
    ids, total = listed(client, job_id=second)
    assert sorted(ids) == sorted([b, c]) and total == 2 and len(set(ids)) == len(ids)
    assert manual not in ids
    everything, _ = listed(client)
    assert {a, b, c, manual} <= set(everything)


def test_job_filter_combines_with_other_filters_and_ids(client):
    first, _second, a, b, _c = make_jobs()
    set_status(client, a, "TO_CONTACT")
    ids, total = listed(client, job_id=first, crm_status="TO_CONTACT")
    assert ids == [a] and total == 1
    all_ids = client.get("/api/crm/leads/ids", params={"job_id": first}).json()
    assert sorted(all_ids["ids"]) == sorted([a, b]) and all_ids["total"] == 2


def test_deleted_and_merged_leads_are_not_listed_twice(client):
    first, _second, a, b, _c = make_jobs()
    with get_session_factory()() as db:
        db.execute(update(Business).where(Business.id == a).values(is_deleted=True))
        db.commit()
    ids, total = listed(client, job_id=first)
    assert ids == [b] and total == 1
    # a lead of another search merged into «Бариста»: its sources move, the lead stays once
    with get_session_factory()() as db:
        other = add_business(db, "Бариста Плюс", job_id=first, phone="+380501000002")
        other_id = other.id
    merged = client.post(f"/api/crm/leads/{b}/phone-matches/{other_id}/merge",
                         json={"keep_id": b})
    assert merged.status_code == 200, merged.text
    ids, total = listed(client, job_id=first)
    assert ids == [b] and total == 1


def test_unknown_or_bad_job_gives_an_empty_or_rejected_list(client):
    make_jobs()
    assert listed(client, job_id=99999) == ([], 0)
    assert client.get("/api/crm/leads?job_id=0").status_code == 422
    assert client.get("/api/crm/leads?job_id=abc").status_code == 422


def test_saved_view_and_report_keep_the_search(client):
    first, *_ = make_jobs()
    view = client.post("/api/crm/views", json={"name": "Пошук", "query": f"job_id={first}"})
    assert view.status_code == 201, view.text
    assert view.json()["query"] == f"job_id={first}" and view.json()["count"] == 2
    bad = client.post("/api/crm/views", json={"name": "Поганий", "query": "job_id=x1"})
    assert bad.status_code == 201 and bad.json()["query"] == ""
    from app.services.crm.leads import LeadFilters
    from app.services.reports.describe import describe_filters

    with get_session_factory()() as db:
        items = describe_filters(db, LeadFilters(job_id=first))
    assert ("Знайдені пошуком", f"#{first} «Кав'ярні Львова»") in items
