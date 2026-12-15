"""Stage 11.2: campaigns, the pipeline search -> verification -> score, market coverage."""
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core.errors import ConflictError, ValidationAppError
from app.database.session import get_session_factory
from app.models import Job
from app.models.automation import CampaignRun, RunStage, RunStatus, RunTrigger, SearchCoverage
from app.models.job import JobStatus, JobType
from app.models.mixins import utcnow
from app.schemas.automation import CampaignCreate, CampaignUpdate
from app.services.campaigns import coverage
from app.services.campaigns import service as campaigns
from app.services.campaigns.pipeline import _verification_job, advance, start_due
from app.services.campaigns.runner import CampaignRunner
from tests.discovery_data import FakeSource, category, make_geography, raw
from tests.discovery_data import run_claimed as run_discovery
from tests.verification_fakes import FakeResolver, FakeWeb
from tests.verification_jobs_data import fake_handler
from tests.verification_jobs_data import run_claimed as run_verification


def _create(db, places, *, slugs=("cafe",), keys=("lviv",), **extra):
    data = CampaignCreate(name=extra.pop("name", "Кав'ярні Львова"),
                          place_ids=[places[k].id for k in keys],
                          category_ids=[category(db, s).id for s in slugs], **extra)
    return campaigns.create_campaign(db, data)


def _run(db, campaign_id) -> CampaignRun:
    db.expire_all()
    return db.scalar(select(CampaignRun).where(CampaignRun.campaign_id == campaign_id)
                     .order_by(CampaignRun.id.desc()).limit(1))


SOURCE = {("Львів", "cafe"): [raw(1, "Кава", phone="+380671234567"), raw(2, "Чай", lat=49.9)]}


def test_full_pipeline_search_verify_score(db):
    places = make_geography(db)
    campaign = _create(db, places)
    run = _run(db, campaign.id)
    assert (run.status, run.stage, run.trigger) == (RunStatus.RUNNING, RunStage.DISCOVERY,
                                                    RunTrigger.MANUAL)
    assert advance(db) == 0  # the search job has not run yet

    assert run_discovery(run.discovery_job_id, FakeSource(SOURCE)) == JobStatus.COMPLETED
    assert advance(db) >= 2  # DISCOVERY -> VERIFICATION, verification job queued
    run = _run(db, campaign.id)
    assert run.stage == RunStage.VERIFICATION and run.verification_job_id
    assert len(run.business_ids) == 2
    job = db.get(Job, run.verification_job_id)
    assert job.type == JobType.VERIFICATION and job.payload["campaign_run_id"] == run.id
    assert advance(db) == 0  # waits for the verification job

    status = run_verification(job.id, fake_handler(FakeWeb(), FakeResolver()))
    assert status == JobStatus.COMPLETED
    assert advance(db) >= 2  # VERIFICATION -> SCORING -> DONE
    run = _run(db, campaign.id)
    assert (run.status, run.stage) == (RunStatus.COMPLETED, RunStage.DONE)
    assert run.stats["businesses"] == 2 and run.stats["new"] == 2
    assert run.stats["verified"] == 2
    assert run.stats["scored"] == 2
    assert run.finished_at is not None
    # the coverage remembers the search
    cell = db.get(SearchCoverage, (places["lviv"].id, category(db, "cafe").id))
    assert cell is not None and cell.searches == 1 and cell.last_received == 2


def test_without_verification_goes_straight_to_scoring(db):
    places = make_geography(db)
    campaign = _create(db, places, verify=False)
    run = _run(db, campaign.id)
    run_discovery(run.discovery_job_id, FakeSource(SOURCE))
    advance(db)
    run = _run(db, campaign.id)
    assert run.status == RunStatus.COMPLETED and run.verification_job_id is None
    assert db.scalar(select(func.count(Job.id)).where(Job.type == JobType.VERIFICATION)) == 0


def test_restart_reuses_the_queued_verification_job(db):
    """A crash right after the verification job was queued: the next advance() finds it."""
    places = make_geography(db)
    campaign = _create(db, places)
    run = _run(db, campaign.id)
    run_discovery(run.discovery_job_id, FakeSource(SOURCE))
    advance(db)
    run = _run(db, campaign.id)
    first = run.verification_job_id
    # simulate the lost update: the run forgot its job
    run.verification_job_id = None
    db.commit()
    assert _verification_job(db, run).id == first
    advance(db)
    assert _run(db, campaign.id).verification_job_id == first
    assert db.scalar(select(func.count(Job.id)).where(Job.type == JobType.VERIFICATION)) == 1


def test_failed_search_fails_the_run(db):
    places = make_geography(db)
    campaign = _create(db, places)
    run = _run(db, campaign.id)
    assert run_discovery(run.discovery_job_id, FakeSource(fail_codes={"Львів"})) \
        == JobStatus.FAILED
    advance(db)
    run = _run(db, campaign.id)
    assert run.status == RunStatus.FAILED and "Пошук" in run.error_message


def test_cancel_stops_the_jobs_and_keeps_the_data(db):
    places = make_geography(db)
    campaign = _create(db, places)
    run = campaigns.cancel_run(db, campaign.id)
    assert run.status == RunStatus.CANCELLED
    job = db.get(Job, run.discovery_job_id)
    assert job.status in (JobStatus.CANCELLED, JobStatus.CANCELLING) or job.cancel_requested
    with pytest.raises(ConflictError):
        campaigns.cancel_run(db, campaign.id)
    # a new run can start after the cancelled one
    assert campaigns.run_now(db, campaign.id).status == RunStatus.RUNNING


def test_one_active_run_per_campaign(db):
    places = make_geography(db)
    campaign = _create(db, places)
    with pytest.raises(ConflictError) as error:
        campaigns.run_now(db, campaign.id)
    assert error.value.code == "campaign_running"
    with pytest.raises(ConflictError):
        campaigns.delete_campaign(db, campaign.id)


def test_schedule_starts_due_runs_once(db):
    places = make_geography(db)
    campaign = _create(db, places, schedule_days=7, run_now=False)
    db.refresh(campaign)
    assert campaign.next_run_at is not None
    assert start_due(db, utcnow() + timedelta(days=1)) == 0  # not due yet
    later = utcnow() + timedelta(days=8)
    assert start_due(db, later) == 1
    run = _run(db, campaign.id)
    assert run.trigger == RunTrigger.SCHEDULE and run.status == RunStatus.RUNNING
    assert start_due(db, later) == 0  # still running: no second run


def test_paused_schedule_does_not_run(db):
    places = make_geography(db)
    campaign = _create(db, places, schedule_days=1, run_now=False)
    campaigns.update_campaign(db, campaign.id, CampaignUpdate(is_active=False))
    assert start_due(db, utcnow() + timedelta(days=30)) == 0


def test_validation_of_targets(db):
    places = make_geography(db)
    with pytest.raises(ValidationAppError):
        campaigns.create_campaign(db, CampaignCreate(name="x", place_ids=[999999],
                                                     category_ids=[category(db, "cafe").id]))
    with pytest.raises(ValidationAppError):
        campaigns.create_campaign(db, CampaignCreate(name="x", place_ids=[places["lviv"].id],
                                                     category_ids=[999999]))


def test_runner_run_once_advances(db):
    places = make_geography(db)
    campaign = _create(db, places)
    run = _run(db, campaign.id)
    run_discovery(run.discovery_job_id, FakeSource(SOURCE))
    runner = CampaignRunner(get_session_factory(), interval=60, start_delay=60)
    assert runner.run_once() >= 1
    assert _run(db, campaign.id).stage == RunStage.VERIFICATION


def test_coverage_matrix(db):
    places = make_geography(db)
    campaign = _create(db, places, slugs=("cafe",), keys=("lviv", "yavoriv"), verify=False)
    run = _run(db, campaign.id)
    run_discovery(run.discovery_job_id, FakeSource(SOURCE))
    data = coverage.matrix(db)
    assert [c["slug"] for c in data["categories"]] == ["cafe"]
    by_place = {row["place"]["name"]: row for row in data["rows"]}
    cafe = str(category(db, "cafe").id)
    assert by_place["Львів"]["cells"][cafe]["found"] == 2
    assert by_place["Львів"]["cells"][cafe]["last_searched_at"] is not None
    assert by_place["Львів"]["place"]["region"] == "Львівська"
    # Яворів was searched and nothing was found: still a row (searched, 0 found)
    assert by_place["Яворів"]["cells"][cafe]["found"] == 0
    assert by_place["Яворів"]["cells"][cafe]["searches"] == 1
    assert data["totals"]["found"] == 2
    only_kyiv = coverage.matrix(db, place_ids=[places["kyiv"].id])
    assert only_kyiv["rows"] == []
    region = coverage.matrix(db, region_id=places["oblast"].id)
    assert len(region["rows"]) == 2


def test_campaign_api(client):
    from app.database.session import get_session_factory as factory

    with factory()() as db:
        places = make_geography(db)
        lviv = places["lviv"].id
        cafe = category(db, "cafe").id
    response = client.post("/api/campaigns", json={"name": "  Кава ", "place_ids": [lviv],
                                                   "category_ids": [cafe], "schedule_days": 7})
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["name"] == "Кава" and data["running"] is True and data["units"] == 1
    assert data["places"] == [{"id": lviv, "name": "Львів"}]
    assert data["last_run"]["stage"] == "DISCOVERY"
    assert data["last_run"]["discovery_job"]["type"] == "DISCOVERY"
    cid = data["id"]
    assert client.post(f"/api/campaigns/{cid}/run").status_code == 409
    assert client.delete(f"/api/campaigns/{cid}").status_code == 409
    assert client.post(f"/api/campaigns/{cid}/cancel").json()["status"] == "CANCELLED"
    patched = client.patch(f"/api/campaigns/{cid}", json={"name": "Кава 2", "is_active": False})
    assert patched.status_code == 200 and patched.json()["next_run_at"] is None
    assert [c["name"] for c in client.get("/api/campaigns").json()] == ["Кава 2"]
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert len(detail["runs"]) == 1
    assert client.post("/api/campaigns", json={"name": "x", "place_ids": [],
                                               "category_ids": [cafe]}).status_code == 422
    assert client.delete(f"/api/campaigns/{cid}").status_code == 204
    assert client.get(f"/api/campaigns/{cid}").status_code == 404
    assert client.get("/api/coverage").status_code == 200


def test_campaign_pages(client):
    for path, marker in (("/lead-finder/campaigns", 'id="cp-root"'),
                         ("/lead-finder/coverage", 'id="cv-root"'),
                         ("/lead-finder", "/lead-finder/campaigns")):
        response = client.get(path)
        assert response.status_code == 200
        assert marker in response.text
        assert response.text.count('aria-current="page"') == 1
