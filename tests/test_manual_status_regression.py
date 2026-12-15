"""Regression: a manual "no website" decision survives automatic re-checks.

Scenario from the bug report: a person sets MANUAL_CONFIRMED_NO_WEBSITE (100%),
then an automatic re-check ends with UNCERTAIN 20% ("Статус встановлено вручну,
автоматична перевірка його не змінила"). The current status must stay manual
everywhere (database, service, job journal, API list / detail / filters, dashboard,
page), the UNCERTAIN result is shown only as the latest check, and the history
keeps both. Network is faked: without a search provider and without resolvable
domains the engine returns exactly UNCERTAIN 20%.
"""
from pathlib import Path

import pytest
from sqlalchemy import select

from app.database.session import get_session_factory
from app.models import Business, Job, JobEvent, WebsiteCheck
from app.models.verification import CheckTrigger, WebsiteStatus
from app.services.verification import service
from app.services.verification.factory import build_engine
from app.services.verification.jobs import create_verification_job
from app.workers.timeutil import as_utc
from tests.verification_fakes import FakeResolver, FakeWeb
from tests.verification_jobs_data import add_business, fake_handler, noop, run_claimed

MANUAL = WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE
JS = Path(__file__).resolve().parents[1] / "frontend" / "static" / "js" / "verification.js"


@pytest.fixture()
def web():
    return FakeWeb()


@pytest.fixture()
def dns():
    return FakeResolver()


def history(db, business_id) -> list[WebsiteCheck]:
    db.expire_all()
    return list(db.scalars(select(WebsiteCheck).where(WebsiteCheck.business_id == business_id)
                           .order_by(WebsiteCheck.id)))


def manual_business(db):
    """A business without any website and with the manual "no website" decision."""
    business = add_business(db, "Шиномонтаж «Колесо»", phone="+380501112233")
    decision = service.set_manual_decision(db, business.id, status=MANUAL, note="Дзвонили")
    db.refresh(business)
    assert (business.website_status, business.website_confidence) == (MANUAL, 1.0)
    return business, decision


def assert_still_manual(db, business_id, decided_at):
    db.expire_all()
    business = db.get(Business, business_id)
    assert business.website_status == MANUAL
    assert business.website_confidence == 1.0
    # The time of the decision, not of the re-check: the summary was not touched.
    assert as_utc(business.website_checked_at) == as_utc(decided_at)


def test_service_recheck_keeps_the_manual_decision(db, web, dns):
    business, decision = manual_business(db)
    engine = build_engine(transport=web.transport, resolver=dns, sleep=noop)
    try:
        for _ in range(3):  # repeated re-checks never change the decision
            check = service.run_check(db, business.id, engine, trigger=CheckTrigger.RECHECK)
            assert (check.status, check.confidence) == (WebsiteStatus.UNCERTAIN, 0.2)
            assert check.reason.endswith(service.MANUAL_KEPT_NOTE)
            assert_still_manual(db, business.id, decision.finished_at)
    finally:
        engine.close()

    rows = history(db, business.id)
    assert [(c.triggered_by, c.status, c.confidence) for c in rows] == [
        (CheckTrigger.MANUAL, MANUAL, 1.0),
        *[(CheckTrigger.RECHECK, WebsiteStatus.UNCERTAIN, 0.2)] * 3,
    ]
    assert rows[0].reason == "Вручну: власного сайту немає. Нотатка: Дзвонили"  # untouched


def test_job_recheck_keeps_the_manual_decision_and_says_so(db, web, dns):
    business, decision = manual_business(db)
    for _ in range(2):
        job = create_verification_job(db, business_ids=[business.id], recheck=True)
        assert run_claimed(job.id, fake_handler(web, dns)) == "COMPLETED"
        assert_still_manual(db, business.id, decision.finished_at)

    rows = history(db, business.id)
    assert [(c.triggered_by, c.status) for c in rows] == [
        (CheckTrigger.MANUAL, MANUAL),
        (CheckTrigger.RECHECK, WebsiteStatus.UNCERTAIN),
        (CheckTrigger.RECHECK, WebsiteStatus.UNCERTAIN),
    ]
    db.expire_all()
    job = db.get(Job, job.id)
    stats = job.cursor["stats"]
    assert stats["UNCERTAIN"] == 1 and stats["manual_kept"] == 1 and job.found_count == 0
    # The journal names the current status first; UNCERTAIN only as the check result.
    [line] = [e.message for e in db.scalars(select(JobEvent).where(JobEvent.job_id == job.id))
              if "Колесо" in e.message]
    assert "чинний статус: сайту немає (підтверджено вручну)" in line
    assert "автоматична перевірка його не змінила" in line
    assert "результат перевірки: невизначено (впевненість 20%)" in line
    assert line.index("чинний статус") < line.index("результат перевірки")


@pytest.fixture()
def session(client):
    with get_session_factory()() as db:
        yield db


def test_api_returns_current_status_and_latest_check_separately(client, session, web, dns):
    business = add_business(session, "Шиномонтаж «Колесо»", phone="+380501112233")
    base = f"/api/verification/businesses/{business.id}"

    manual = client.post(f"{base}/manual", json={"decision": "NO_WEBSITE"}).json()
    assert (manual["website_status"], manual["website_confidence"]) == (MANUAL, 1.0)
    assert manual["status_is_manual"] and manual["last_check_status"] == MANUAL
    assert manual["last_check_kept_manual"] is False  # the decision itself

    # "Перевірити зараз": the page starts a re-check job for this one business.
    job = client.post("/api/verification/jobs", json={
        "business_ids": [business.id], "recheck": True, "collect_contacts": True}).json()
    assert run_claimed(job["id"], fake_handler(web, dns)) == "COMPLETED"

    detail = client.get(base).json()
    list_row = client.get("/api/verification/businesses").json()["items"][0]
    for row in (detail, list_row):
        # Current status of the business: still the manual decision.
        assert row["website_status"] == MANUAL and row["website_confidence"] == 1.0
        assert row["website_checked_at"] == manual["website_checked_at"]
        assert row["status_is_manual"] is True
        # The latest check result, separately.
        assert row["last_check_status"] == "UNCERTAIN" and row["last_check_confidence"] == 0.2
        assert row["last_triggered_by"] == "RECHECK" and row["last_check_kept_manual"] is True
        assert row["last_check_error"] is None and row["last_check_at"]
        assert service.MANUAL_KEPT_NOTE in row["last_reason"]

    checks = client.get(f"{base}/checks").json()["items"]
    assert [(c["triggered_by"], c["status"], c["confidence"]) for c in checks] == [
        ("RECHECK", "UNCERTAIN", 0.2), ("MANUAL", MANUAL, 1.0)]
    assert detail["last_check_id"] == checks[0]["id"]

    # Filters and the dashboard use the current status, not the latest check.
    def total(status):
        return client.get(f"/api/verification/businesses?status={status}").json()["total"]

    assert total(MANUAL) == 1 and total("UNCERTAIN") == 0
    kpis = {k["key"]: k["value"] for k in client.get("/api/dashboard").json()["kpis"]}
    assert kpis["confirmed_no_website"] == 1 and kpis["needs_verification"] == 0

    events = client.get(f"/api/discovery/jobs/{job['id']}/events").json()
    assert any("чинний статус: сайту немає (підтверджено вручну)" in e["message"]
               for e in events)


def test_automatic_status_is_still_replaced_by_a_recheck(client, session, web, dns):
    """Only manual statuses are protected: an automatic status follows the latest check."""
    business = add_business(session, "Шиномонтаж «Колесо»", phone="+380501112233",
                            status=WebsiteStatus.WEBSITE_NOT_FOUND)
    job = client.post("/api/verification/jobs",
                      json={"business_ids": [business.id], "recheck": True}).json()
    run_claimed(job["id"], fake_handler(web, dns))
    row = client.get(f"/api/verification/businesses/{business.id}").json()
    assert row["website_status"] == row["last_check_status"] == "UNCERTAIN"
    assert row["status_is_manual"] is False and row["last_check_kept_manual"] is False


def test_page_shows_the_business_status_not_the_latest_check():
    js = JS.read_text(encoding="utf-8")
    # Title and list badge: the business status only.
    assert 'badge(WEBSITE, d.website_status, "Не перевірено")' in js
    assert 'badge(WEBSITE, b.website_status, "Не перевірено")' in js
    assert "badge(WEBSITE, d.last_check_status" in js  # only on the "Остання перевірка" line
    assert "badge(WEBSITE, b.last_check_status" not in js
    for marker in ("Чинний статус: ", "Остання перевірка: ", "чинний статус не змінено",
                   "остання перевірка: ", "last_check_kept_manual", "manual_kept"):
        assert marker in js, marker
    assert "Висновок:" not in js  # the latest reason is no longer shown as the conclusion
