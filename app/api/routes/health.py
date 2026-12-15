"""Health endpoint: checks the database and the migration state."""
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.health import HealthResponse
from app.services.system import migration_state

logger = logging.getLogger(__name__)

router = APIRouter(tags=["system"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse}},
)
def health(db: Session = Depends(get_db)):
    settings = get_settings()

    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Health check: database is unreachable")
        body = HealthResponse(
            status="degraded",
            app=settings.app_name,
            version=settings.app_version,
            database="error",
            migrations="unknown",
        )
        return JSONResponse(status_code=503, content=body.model_dump())

    migrations, revision = migration_state(db)

    return HealthResponse(
        status="ok" if migrations == "applied" else "degraded",
        app=settings.app_name,
        version=settings.app_version,
        database="ok",
        migrations=migrations,
        revision=revision,
    )

