"""Is the public demo server running? One short local request to its /healthz."""
import time
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.schemas.publishing import ServerStatus
from app.services.publishing import sites
from app.services.publishing.common import local_address, public_base

COMMAND = r".\.venv\Scripts\python.exe -m app.public_server  (або run_public.bat)"
CACHE_SECONDS = 5.0
_cache: dict[str, tuple[float, bool]] = {}


def probe(address: str, *, timeout: float = 0.5, now: Optional[float] = None) -> bool:
    moment = time.monotonic() if now is None else now
    cached = _cache.get(address)
    if cached is not None and moment - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        response = httpx.get(f"{address}/healthz", timeout=timeout, follow_redirects=False)
        running = response.status_code == 200 and \
            response.json().get("service") == "prospect-public"
    except (httpx.HTTPError, ValueError):
        running = False
    _cache[address] = (moment, running)
    return running


def forget() -> None:
    _cache.clear()


def server_status(db: Session, settings: Settings) -> ServerStatus:
    local = local_address(settings)
    base, source = public_base(db, settings)
    return ServerStatus(running=probe(local), local_address=local, base_url=base,
                        source=source, external=source != "local",
                        feedback_enabled=settings.public_feedback_enabled,
                        site_dir=str(sites.root(settings)), command=COMMAND)
