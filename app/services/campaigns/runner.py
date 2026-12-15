"""CampaignRunner: a daemon thread that advances the campaign pipeline (stage 11.2)."""
import logging
import threading
from typing import Optional

from sqlalchemy.orm import sessionmaker

from app.database.readiness import STAGE_11_2
from app.services.campaigns.pipeline import advance
from app.services.schema_guard import is_ready

logger = logging.getLogger(__name__)


class CampaignRunner:
    def __init__(self, session_factory: sessionmaker, *, interval: float = 15.0,
                 start_delay: float = 5.0) -> None:
        self.session_factory = session_factory
        self.interval = interval
        self.start_delay = start_delay
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="campaign-runner", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self._thread = None

    def wake(self) -> None:
        self._wake.set()

    def run_once(self) -> int:
        try:
            with self.session_factory() as db:
                if not is_ready(db, STAGE_11_2):
                    return 0
                return advance(db)
        except Exception:  # noqa: BLE001 - keep the thread alive
            logger.exception("Campaign pipeline step failed; will retry")
            return 0

    def _loop(self) -> None:
        if self._stop.wait(self.start_delay):
            return
        while not self._stop.is_set():
            self.run_once()
            self._wake.wait(self.interval)
            self._wake.clear()
