"""Background recalculation of stale scores (a daemon thread, separate from the job
queue so it never delays searches or website checks).

Wakes up shortly after start, when the rules change (wake()) and every few minutes as
a safety net; works in batches of 500 with a short pause between them, so the database
stays responsive for the user.
"""
import logging
import threading
import time
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import sessionmaker

from app.models.mixins import utcnow
from app.services.scoring import service, tracking

logger = logging.getLogger(__name__)


class ScoreRefresher:
    def __init__(self, session_factory: sessionmaker, *, interval: float = 300.0,
                 start_delay: float = 3.0, pause: float = 0.05) -> None:
        self.session_factory = session_factory
        self.interval = interval
        self.start_delay = start_delay
        self.pause = pause
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.running = False
        self.last_run_at: Optional[datetime] = None
        self.last_count = 0

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="score-refresher", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self._thread = None

    def wake(self) -> None:
        self._wake.set()

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def run_once(self) -> int:
        self.running = True
        total = 0
        try:
            while not self._stop.is_set():
                with self.session_factory() as db:
                    db.info[tracking.INTERNAL] = True
                    done = service.refresh_stale(db, limit=service.BATCH, stop=self._stop)
                total += done
                if done < service.BATCH:
                    break
                time.sleep(self.pause)  # let user requests write between batches
        except Exception:  # noqa: BLE001 - keep the thread alive
            logger.exception("Background lead scoring failed; will retry")
        finally:
            self.running = False
            self.last_run_at = utcnow()
            self.last_count = total
        if total:
            logger.info("Lead scores recalculated: %s", total)
        return total

    def _loop(self) -> None:
        if self._stop.wait(self.start_delay):
            return
        while not self._stop.is_set():
            self._wake.clear()
            self.run_once()
            self._wake.wait(self.interval)
