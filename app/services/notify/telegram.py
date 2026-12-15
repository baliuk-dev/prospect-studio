"""Telegram delivery channel: sends campaign reports to one chat through the Bot API.

Plugs into app/services/notify/channels.py (see its docstring). Only CAMPAIGN
notifications are sent: step / reminder notifications would flood the chat.
"""
import logging
from typing import Optional

import httpx

from app.models.sequences import Notification, NotificationKind

logger = logging.getLogger(__name__)


class TelegramChannel:
    name = "telegram"

    def __init__(self, token: str, chat_id: str, client: Optional[httpx.Client] = None) -> None:
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"
        self.chat_id = chat_id
        # The request runs inside the caller's database transaction: keep the wait short.
        self.client = client or httpx.Client(timeout=5)

    def deliver(self, item: Notification) -> bool:
        if item.kind != NotificationKind.CAMPAIGN:
            return False
        text = f"{item.title}\n{item.body}" if item.body else item.title
        try:
            response = self.client.post(self.url, json={"chat_id": self.chat_id, "text": text})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            # Never log exc itself: httpx puts the URL (= the bot token) in its message.
            logger.warning("Telegram delivery failed: %s", type(exc).__name__)
            return False
        return True
