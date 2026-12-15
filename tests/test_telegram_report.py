"""Telegram campaign report: the channel posts only CAMPAIGN items and survives errors;
a finished run puts its best no-site leads into the notification body."""
import json

import httpx
from sqlalchemy import select, update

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
