"""Telegram campaign report: the channel posts only CAMPAIGN items and survives errors;
a finished run reports its counts, website statuses and best leads, under 1000 characters."""
import json
import logging

import httpx
from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import setup_logging, shutdown_logging
from app.models import Business, Job
from app.models.job import JobStatus
from app.models.sequences import Notification, NotificationKind
from app.models.verification import WebsiteStatus
from app.services.campaigns.pipeline import advance, report_body
from app.services.notify import channels
from app.services.notify.telegram import TelegramChannel
from tests.test_stage11_2_campaigns import SOURCE, _create, _run
from tests.discovery_data import FakeSource, make_geography, raw
from tests.discovery_data import run_claimed as run_discovery
from tests.verification_fakes import FakeResolver, FakeWeb
from tests.verification_jobs_data import fake_handler
from tests.verification_jobs_data import run_claimed as run_verification


def _channel(handler) -> TelegramChannel:
    return TelegramChannel("TOKEN", "42", httpx.Client(transport=httpx.MockTransport(handler)))


def test_channel_sends_only_campaign_items_and_never_raises():
    sent = []

    def ok(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    channel = _channel(ok)
    assert channel.deliver(Notification(kind=NotificationKind.STEP, title="x")) is False
    assert channel.deliver(Notification(kind=NotificationKind.CAMPAIGN, title="T", body="B"))
    assert sent == [{"chat_id": "42", "text": "T\nB"}]
    assert _channel(lambda r: httpx.Response(401)).deliver(
        Notification(kind=NotificationKind.CAMPAIGN, title="T")) is False


def _finished_run(db, source, **options):
    """A campaign run through the real pipeline: search, website check (fake network, no
    web search provider, as in production now), scoring."""
    campaign = _create(db, make_geography(db), **options)
    run = _run(db, campaign.id)
    assert run_discovery(run.discovery_job_id, FakeSource(source)) == JobStatus.COMPLETED
    advance(db)
    run = _run(db, campaign.id)
    if run.verification_job_id:
        status = run_verification(run.verification_job_id,
                                  fake_handler(FakeWeb(), FakeResolver()))
        assert status == JobStatus.COMPLETED and db.get(Job, run.verification_job_id)
        advance(db)
    return _run(db, campaign.id)


def test_report_with_unconfirmed_sites_is_not_empty(db):
    sent = []
    channels.register(_channel(lambda r: sent.append(json.loads(r.content))
                               or httpx.Response(200, json={})))
    try:
        run = _finished_run(db, SOURCE)
    finally:
        channels.unregister("telegram")
    # Realistic data: nothing was set by hand, the check could not confirm any site.
    assert set(db.scalars(select(Business.website_status))) == {WebsiteStatus.UNCERTAIN}
    item = db.scalar(select(Notification).where(Notification.kind == NotificationKind.CAMPAIGN))
    assert "telegram" in item.channels and sent[0]["text"] == f"{item.title}\n{item.body}"
    assert item.title == "Кампанія «Кав'ярні Львова» завершена"
    lines = item.body.split("\n")
    assert lines[0] == "Знайдено: 2, нових: 2"
    assert lines[1] == "Сайти: не підтверджено 2"
    assert lines[2] == "Топ-2 за оцінкою:"
    leads = "\n".join(lines[3:])
    assert len(lines) == 5 and "Кава" in leads and "Чай" in leads
    assert "+380671234567" in leads and leads.count("сайт не підтверджено") == 2
    assert "не знайдено" not in item.body and "без сайту" not in item.body
    assert "гарячих" not in item.body and run.stats.get("hot", 0) == 0
    assert "гарячих: 3" in report_body(db, run, {**run.stats, "hot": 3})


def test_report_stays_under_1000_characters(db):
    source = {("Львів", "cafe"): [raw(i, f"Кав'ярня {i} " + "дуже довга назва " * 12,
                                       lat=49.84 + i / 100, phone=f"+38067123456{i}",
                                       email=f"{'x' * 60}{i}@example.com")
                                   for i in range(1, 8)]}
    run = _finished_run(db, source, verify=False)
    body = report_body(db, run, {**run.stats, "hot": 7})
    lines = body.split("\n")
    assert len(body) <= 1000 and len(lines) == 8  # nothing was cut off at the end
    assert lines[1] == "Сайти: не перевірено 7" and lines[2] == "Топ-5 за оцінкою:"
    assert all(len(line) <= 130 for line in lines) and lines[-1].startswith("5. ")


SECRET = "123456789:AAH-test-secret-token"


def test_bot_token_never_reaches_the_log(env, caplog):
    """httpx logs every request URL at INFO; setup_logging must keep it out of our logs."""
    def refused(request):
        raise httpx.ConnectError("connection refused", request=request)

    settings = get_settings()
    setup_logging(settings)
    try:
        caplog.set_level(logging.DEBUG)  # as verbose as it gets: still no URL
        for handler in (lambda r: httpx.Response(200, json={"ok": True}),
                        lambda r: httpx.Response(401), refused):
            channel = TelegramChannel(SECRET, "42",
                                      httpx.Client(transport=httpx.MockTransport(handler)))
            channel.deliver(Notification(kind=NotificationKind.CAMPAIGN, title="T"))
    finally:
        shutdown_logging()
    messages = [record.getMessage() for record in caplog.records]
    assert not any(SECRET in m for m in messages)
    warnings = [m for m in messages if "Telegram delivery failed" in m]
    assert warnings == ["Telegram delivery failed: HTTPStatusError",
                        "Telegram delivery failed: ConnectError"]
    assert not any("api.telegram.org" in m for m in warnings)
    log_file = (settings.effective_log_dir / "app.log").read_text(encoding="utf-8")
    assert "Telegram delivery failed" in log_file and SECRET not in log_file
