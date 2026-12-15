"""Telegram campaign report: the channel posts only CAMPAIGN items and survives errors;
a finished run puts its best no-site leads into the notification body."""
import json
import logging

import httpx
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.logging import setup_logging, shutdown_logging
from app.models import Business
from app.models.job import JobStatus
from app.models.sequences import Notification, NotificationKind
from app.models.verification import WebsiteStatus
from app.services.campaigns.pipeline import advance
from app.services.notify import channels
from app.services.notify.telegram import TelegramChannel
from tests.test_stage11_2_campaigns import SOURCE, _create, _run
from tests.discovery_data import FakeSource, make_geography
from tests.discovery_data import run_claimed as run_discovery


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


def test_finished_run_reports_top_leads_to_telegram(db):
    sent = []
    channels.register(_channel(lambda r: sent.append(json.loads(r.content))
                               or httpx.Response(200, json={})))
    try:
        campaign = _create(db, make_geography(db), verify=False)
        run = _run(db, campaign.id)
        assert run_discovery(run.discovery_job_id, FakeSource(SOURCE)) == JobStatus.COMPLETED
        db.execute(update(Business).values(website_status=WebsiteStatus.WEBSITE_NOT_FOUND))
        db.commit()  # what the verification stage would have found
        advance(db)
    finally:
        channels.unregister("telegram")
    item = db.scalar(select(Notification).where(Notification.kind == NotificationKind.CAMPAIGN))
    assert "telegram" in item.channels
    assert "Топ без сайту" in sent[0]["text"] and "Кава" in sent[0]["text"]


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
