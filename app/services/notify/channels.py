"""Delivery channels of notifications.

Every notification is first stored in the notifications table: that row IS the in-app
(browser) channel — open pages poll /api/notifications and show a toast or, if the person
allowed it, a desktop notification. Extra channels implement NotificationChannel and are
registered with register(); a failing channel is logged and never breaks the caller.

A Telegram channel (later) only needs a class with `name = "telegram"` and deliver()
that calls the Bot API with a token from .env — no change of the core is required.
"""
import logging
from typing import Protocol, runtime_checkable

from app.models.sequences import Notification

logger = logging.getLogger(__name__)


@runtime_checkable
class NotificationChannel(Protocol):
    name: str

    def deliver(self, item: Notification) -> bool:
        """True if delivered. Must not raise for an expected failure (network, ...)."""
        ...


class BrowserChannel:
    """The stored row is the feed the browser polls: nothing else to do."""

    name = "browser"

    def deliver(self, item: Notification) -> bool:
        return True


_channels: list[NotificationChannel] = [BrowserChannel()]


def channels() -> list[NotificationChannel]:
    return list(_channels)


def register(channel: NotificationChannel) -> None:
    if not isinstance(channel, NotificationChannel):
        raise TypeError("A notification channel needs `name` and `deliver(item)`")
    if any(existing.name == channel.name for existing in _channels):
        raise ValueError(f"Channel {channel.name!r} is already registered")
    _channels.append(channel)


def unregister(name: str) -> None:
    """Remove a channel (tests); the browser channel always stays."""
    if name == BrowserChannel.name:
        return
    _channels[:] = [c for c in _channels if c.name != name]


def dispatch(item: Notification) -> list[str]:
    delivered = []
    for channel in _channels:
        try:
            if channel.deliver(item):
                delivered.append(channel.name)
        except Exception:  # noqa: BLE001 - a broken channel must not break the app
            logger.exception("Notification channel %s failed", channel.name)
    return delivered
