"""Stage 12.4 (2.2.0): Verification Quick Review — the next undetermined business, city and
category filters, and a manual decision that never silently replaces another person's
decision. Nothing is checked or searched by itself. No network anywhere."""
import pytest

from app.database.session import get_session_factory
from app.models import Business, Category
from app.models.verification import WebsiteStatus
from tests.crm_data import error_code
from tests.verification_jobs_data import add_business


@pytest.fixture()
def base(client):
    with get_session_factory()() as db:
        cafe = db.query(Category).filter_by(slug="cafe").first()  # seeded by the migrations
        assert cafe is not None
        rows = {
            "a": add_business(db, "Аптека Добра", city="Львів"),
            "b": add_business(db, "Булочна", city="Київ", status=WebsiteStatus.UNCERTAIN),
            "c": add_business(db, "Вареники", city="Львів", status=WebsiteStatus.WEBSITE_FOUND),
            "d": add_business(db, "Гриль", city="Львів", status=WebsiteStatus.UNCERTAIN),
            "e": add_business(db, "Дім кави", city="Львів",
                              status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE),
        }
        for key in ("a", "d"):
            db.get(Business, rows[key].id).category_id = cafe.id
        db.commit()
        return {key: row.id for key, row in rows.items()} | {"cafe": cafe.id}


def ids(client, **params):
    response = client.get("/api/verification/businesses", params=params)
    assert response.status_code == 200, response.text
    return [i["id"] for i in response.json()["items"]]


def next_of(client, **params) -> dict:
    response = client.get("/api/verification/businesses/next", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_undetermined_status_filter(client, base):
    assert ids(client, status="UNDETERMINED") == [base["a"], base["b"], base["d"]]
    assert ids(client, status="UNCERTAIN") == [base["b"], base["d"]]
    assert ids(client, status="UNCHECKED") == [base["a"]]
    total = client.get("/api/verification/businesses/ids",
                       params={"status": "UNDETERMINED"}).json()["total"]
    assert total == 3


def test_city_and_category_filters(client, base):
    assert ids(client, city="Київ") == [base["b"]]
    assert ids(client, city="Львів", status="UNDETERMINED") == [base["a"], base["d"]]
    assert ids(client, category_id=base["cafe"]) == [base["a"], base["d"]]
    assert ids(client, category_id=base["cafe"], status="UNCERTAIN") == [base["d"]]
    assert ids(client, city="Одеса") == []
    selected = client.get("/api/verification/businesses/ids",
                          params={"city": "Львів", "category_id": base["cafe"]}).json()
    assert selected["ids"] == [base["a"], base["d"]]


def test_next_undetermined_walks_in_list_order_and_wraps(client, base):
    first = next_of(client)
    assert first["id"] == base["a"] and first["remaining"] == 3 and first["position"] == 0
    second = next_of(client, after_id=base["a"])
    assert second["id"] == base["b"] and second["position"] == 1
    # skips the decided ones (c: site found, e: decided by a person)
    third = next_of(client, after_id=base["b"])
    assert third["id"] == base["d"] and third["position"] == 3 and not third["wrapped"]
    wrapped = next_of(client, after_id=base["d"])
    assert wrapped["id"] == base["a"] and wrapped["wrapped"] is True
    after_decided = next_of(client, after_id=base["c"])
    assert after_decided["id"] == base["d"]


def test_next_respects_the_filters(client, base):
    lviv = next_of(client, city="Львів", after_id=base["a"])
    assert lviv["id"] == base["d"] and lviv["remaining"] == 2
    uncertain = next_of(client, status="UNCERTAIN")
    assert uncertain["id"] == base["b"] and uncertain["remaining"] == 2
    # a filter on decided statuses still looks for undetermined ones (position unknown)
    decided = next_of(client, status="WEBSITE_FOUND")
    assert decided["id"] == base["a"] and decided["position"] is None
    nothing = next_of(client, city="Одеса")
    assert nothing == {"id": None, "remaining": 0, "position": None, "wrapped": False}


def test_next_is_read_only(client, base):
    before = ids(client, status="UNDETERMINED")
    for _ in range(3):
        next_of(client, after_id=base["a"])
    assert ids(client, status="UNDETERMINED") == before
    with get_session_factory()() as db:
        assert db.get(Business, base["a"]).website_status is None


def test_manual_decision_with_the_expected_status(client, base):
    url = f"/api/verification/businesses/{base['a']}/manual"
    done = client.post(url, json={"decision": "NO_WEBSITE", "expected_status": "UNCHECKED"})
    assert done.status_code == 200, done.text
    assert done.json()["website_status"] == WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
    # a second tab still thinks it was unchecked: the person's decision is kept
    stale = client.post(url, json={"decision": "HAS_WEBSITE", "url": "https://dobra.ua",
                                   "expected_status": "UNCHECKED"})
    assert stale.status_code == 409 and error_code(stale) == "stale_status"
    with get_session_factory()() as db:
        assert db.get(Business, base["a"]).website_status == \
            WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
    # changing it knowingly (the current status as expected) is allowed
    changed = client.post(url, json={"decision": "HAS_WEBSITE", "url": "https://dobra.ua",
                                     "expected_status": "MANUAL_CONFIRMED_NO_WEBSITE"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["website_status"] == WebsiteStatus.WEBSITE_FOUND


def test_automatic_status_can_be_replaced_by_a_person(client, base):
    # «Невизначено» came from a check, not from a person: no conflict even if it changed
    url = f"/api/verification/businesses/{base['b']}/manual"
    done = client.post(url, json={"decision": "NO_WEBSITE", "expected_status": "UNCHECKED"})
    assert done.status_code == 200, done.text
    assert next_of(client)["remaining"] == 2


def test_manual_decision_without_expected_status_works_as_before(client, base):
    url = f"/api/verification/businesses/{base['e']}/manual"
    done = client.post(url, json={"decision": "HAS_WEBSITE", "url": "https://dimkavy.ua"})
    assert done.status_code == 200, done.text
    bad = client.post(url, json={"decision": "NO_WEBSITE", "expected_status": "BAD"})
    assert bad.status_code == 422


def test_bad_filter_values_are_rejected(client):
    assert client.get("/api/verification/businesses?category_id=0").status_code == 422
    assert client.get("/api/verification/businesses/next?after_id=0").status_code == 422
    assert client.get("/api/verification/businesses/next?status=BAD").status_code == 422
