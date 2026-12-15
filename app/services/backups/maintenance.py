"""Maintenance mode for a restore: new requests wait outside, running ones finish first.

While it is on, every /api request (except health and the backup status) and every page
gets 503 with a clear message; static files are served. The restore waits until the
requests that were already running have finished, then swaps the database.
"""
import threading
import time
from typing import Optional

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse

ALLOWED = ("/api/health", "/api/backups/status", "/static/", "/favicon")
MESSAGE = ("Відновлення резервної копії: застосунок недоступний кілька секунд. Онови "
           "сторінку трохи згодом")


class Maintenance:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False
        self.reason: Optional[str] = None
        self._running = 0
        self._idle = threading.Condition(self._lock)

    @property
    def active(self) -> bool:
        return self._active

    def begin(self, reason: str) -> None:
        with self._lock:
            self._active = True
            self.reason = reason

    def end(self) -> None:
        with self._lock:
            self._active = False
            self.reason = None

    def enter(self) -> None:
        with self._lock:
            self._running += 1

    def leave(self) -> None:
        with self._lock:
            self._running -= 1
            self._idle.notify_all()

    def wait_idle(self, *, own: int = 1, timeout: float = 30.0) -> bool:
        """Wait until only `own` requests (the restore itself) are running."""
        deadline = time.monotonic() + timeout
        with self._lock:
            while self._running > own:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._idle.wait(remaining)
            return True


state = Maintenance()


async def middleware(request: Request, call_next):
    path = request.url.path
    if state.active and not path.startswith(ALLOWED):
        if path.startswith("/api/"):
            return JSONResponse(status_code=503, content={"error": {
                "code": "maintenance", "message": MESSAGE, "details": None}})
        return HTMLResponse(status_code=503, content=(
            "<!doctype html><html lang=\"uk\"><meta charset=\"utf-8\">"
            "<meta http-equiv=\"refresh\" content=\"5\"><title>PROSPECT STUDIO</title>"
            "<body style=\"font-family:system-ui;background:#0b0d12;color:#e8eaf0;"
            "display:grid;place-items:center;height:100vh;margin:0\"><p>"
            + MESSAGE + "</p></body></html>"))
    tracked = not path.startswith("/static/")
    if tracked:
        state.enter()
    try:
        return await call_next(request)
    finally:
        if tracked:
            state.leave()
