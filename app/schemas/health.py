from typing import Literal, Optional

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app: str
    version: str
    database: Literal["ok", "error"]
    migrations: Literal["applied", "not_applied", "unknown"]
    revision: Optional[str] = None

