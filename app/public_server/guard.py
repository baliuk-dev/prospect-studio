"""Abuse limits of the public server: client address, rate limits, signed form tokens.

- The client address is the TCP peer; CF-Connecting-IP / X-Forwarded-For are trusted only
  when the peer is this computer (a tunnel such as cloudflared connects from 127.0.0.1).
- Windows are in memory (one process) and bounded: at most MAX_KEYS addresses are tracked,
  the oldest are dropped first.
- A form token is "ts.nonce.signature" (HMAC-SHA256 with this server's own secret): a form
  sent sooner than MIN_FORM_SECONDS after the page was opened, later than
  MAX_FORM_SECONDS, or a second time with the same nonce is refused. Together with the
  hidden honeypot field it replaces a captcha (no third-party service, no tracking).
"""
import hashlib
import hmac
import ipaddress
import secrets
import time
from collections import OrderedDict, deque
from pathlib import Path
from typing import Optional

from app.public_server.layout import SECRET_FILE

MAX_KEYS = 10000
MIN_FORM_SECONDS = 3
MAX_FORM_SECONDS = 2 * 3600


def _is_loopback(host: Optional[str]) -> bool:
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _valid_ip(value: str) -> Optional[str]:
    value = value.strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def client_ip(peer: Optional[str], headers) -> tuple[str, bool]:
    """(address, forwarded): the visitor's address and whether it came through a proxy."""
    if _is_loopback(peer):
        forwarded = headers.get("cf-connecting-ip") or ""
        if not forwarded:
            chain = headers.get("x-forwarded-for") or ""
            forwarded = chain.split(",")[0] if chain else ""
        address = _valid_ip(forwarded) if forwarded else None
        if address:
            return address, True
    return peer or "unknown", False


class Window:
    """At most `limit` events per `seconds` per key."""

    def __init__(self, limit: int, seconds: float) -> None:
        self.limit = limit
        self.seconds = seconds
        self._events: "OrderedDict[str, deque]" = OrderedDict()

    def _queue(self, key: str, now: float) -> deque:
        queue = self._events.get(key)
        if queue is None:
            queue = deque()
            self._events[key] = queue
            while len(self._events) > MAX_KEYS:
                self._events.popitem(last=False)
        else:
            self._events.move_to_end(key)
        while queue and now - queue[0] >= self.seconds:
            queue.popleft()
        return queue

    def blocked(self, key: str, now: Optional[float] = None) -> bool:
        moment = time.monotonic() if now is None else now
        return len(self._queue(key, moment)) >= self.limit

    def hit(self, key: str, now: Optional[float] = None) -> bool:
        """Count one event; False when the key is over the limit (the event is refused)."""
        moment = time.monotonic() if now is None else now
        queue = self._queue(key, moment)
        if len(queue) >= self.limit:
            return False
        queue.append(moment)
        return True


class Penalty:
    """Too many unknown addresses from one client: everything is refused for a while."""

    def __init__(self, limit: int = 30, seconds: float = 60.0, block: float = 600.0) -> None:
        self.window = Window(limit, seconds)
        self.block = block
        self._until: "OrderedDict[str, float]" = OrderedDict()

    def blocked(self, key: str, now: Optional[float] = None) -> bool:
        moment = time.monotonic() if now is None else now
        until = self._until.get(key)
        if until is None:
            return False
        if moment >= until:
            self._until.pop(key, None)
            return False
        return True

    def miss(self, key: str, now: Optional[float] = None) -> None:
        moment = time.monotonic() if now is None else now
        if not self.window.hit(key, moment) or self.window.blocked(key, moment):
            self._until[key] = moment + self.block
            self._until.move_to_end(key)
            while len(self._until) > MAX_KEYS:
                self._until.popitem(last=False)


def load_secret(root: Path) -> bytes:
    """This server's own key (created on the first start, never shared with the app)."""
    path = root / SECRET_FILE
    try:
        value = bytes.fromhex(path.read_text(encoding="ascii").strip())
        if len(value) >= 32:
            return value
    except (OSError, ValueError):
        pass
    root.mkdir(parents=True, exist_ok=True)
    value = secrets.token_bytes(32)
    temp = path.with_suffix(".tmp")
    temp.write_text(value.hex(), encoding="ascii")
    try:
        temp.chmod(0o600)
    except OSError:
        pass
    temp.replace(path)
    return value


def _sign(secret: bytes, token: str, stamp: int, nonce: str) -> str:
    message = f"{token}.{stamp}.{nonce}".encode("ascii")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()[:32]


def form_token(secret: bytes, token: str, now: Optional[float] = None) -> str:
    stamp = int(time.time() if now is None else now)
    nonce = secrets.token_hex(12)
    return f"{stamp}.{nonce}.{_sign(secret, token, stamp, nonce)}"


def check_form_token(secret: bytes, token: str, value: str,
                     now: Optional[float] = None) -> tuple[Optional[str], Optional[str]]:
    """(nonce, None) for a valid token, (None, reason) otherwise:
    reason "invalid" | "early" | "expired"."""
    parts = (value or "").split(".")
    if len(parts) != 3 or not parts[0].isdigit() or len(parts[0]) > 12 \
            or len(parts[1]) != 24 or len(parts[2]) != 32:
        return None, "invalid"
    stamp, nonce, signature = int(parts[0]), parts[1], parts[2]
    try:
        int(nonce, 16)
    except ValueError:
        return None, "invalid"
    if not hmac.compare_digest(signature, _sign(secret, token, stamp, nonce)):
        return None, "invalid"
    age = (time.time() if now is None else now) - stamp
    if age < MIN_FORM_SECONDS:
        return None, "early"
    if age > MAX_FORM_SECONDS:
        return None, "expired"
    return nonce, None
