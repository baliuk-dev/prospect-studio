"""FastAPI application factory."""
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import make_url

from app.api.routes import (
    analytics,
    automation_pages,
    backups,
    campaigns,
    categories,
    comms,
    comms_pages,
    crm,
    dashboard,
    demo_library,
    demo_studio,
    demo_studio_page,
    discovery,
    exports,
    geo,
    health,
    imports,
    lead_finder,
    leads_page,
    pages,
    public_demo,
    publishing,
    reports,
    reports_page,
    sales,
    sales_pages,
    scoring,
    sequences,
    sequences_pages,
    verification,
    verification_page,
    workflow,
)
from app.api.routes import settings as settings_routes
from app.core import request_guard
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import redact, setup_logging, shutdown_logging
from app.core.templating import STATIC_DIR
from app.database.session import dispose_engine, get_session_factory, init_engine
from app.services.backups import maintenance
from app.services.backups.service import BackupScheduler
from app.services.campaigns.runner import CampaignRunner
from app.services.notify import channels as notify_channels
from app.services.notify.scanner import NotifyRunner
from app.services.notify.telegram import TelegramChannel
from app.services.scoring.refresher import ScoreRefresher
from app.workers.registry import default_handlers
from app.workers.runner import Worker

logger = logging.getLogger(__name__)


class Services:
    """Background threads that use the database: the job worker and the score refresher.
    A restore stops them, swaps the database and starts them again."""

    def __init__(self, app: FastAPI, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self.worker = None
        self.refresher = None
        self.campaigns = None
        self.notifier = None

    def start(self) -> None:
        factory = get_session_factory()
        if self.settings.worker_enabled:
            self.worker = Worker(factory, self.settings, default_handlers())
            self.worker.start()
        if self.settings.scoring_background:
            self.refresher = ScoreRefresher(factory)
            self.refresher.start()
        # The campaign pipeline only makes sense when jobs are executed.
        if self.settings.worker_enabled and self.settings.campaigns_background:
            self.campaigns = CampaignRunner(factory,
                                            interval=self.settings.campaign_poll_seconds)
            self.campaigns.start()
        # Stage 11.4: due steps and reminders -> notifications (also only with the worker:
        # without it the notifications API scans on its own, throttled).
        if self.settings.worker_enabled and self.settings.notifications_background:
            self.notifier = NotifyRunner(factory, interval=self.settings.notify_scan_seconds)
            self.notifier.start()
        self.app.state.worker = self.worker
        self.app.state.score_refresher = self.refresher
        self.app.state.campaign_runner = self.campaigns
        self.app.state.notify_runner = self.notifier

    def stop(self) -> None:
        # Stage 12.3: background Excel exports read the database too.
        from app.services.exports import jobs as export_jobs

        export_jobs.cancel_all()
        if self.notifier is not None:
            self.notifier.stop()
        if self.campaigns is not None:
            self.campaigns.stop()
        if self.worker is not None:
            self.worker.stop()
        if self.refresher is not None:
            self.refresher.stop()
        self.worker = self.refresher = self.campaigns = self.notifier = None
        self.app.state.worker = None
        self.app.state.score_refresher = None
        self.app.state.campaign_runner = None
        self.app.state.notify_runner = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_directories()
    setup_logging(settings)
    init_engine(settings.effective_database_url, echo=settings.sql_echo)
    safe_url = make_url(settings.effective_database_url).render_as_string(hide_password=True)
    logger.info("%s v%s started, database: %s", settings.app_name, settings.app_version, safe_url)

    services = Services(app, settings)
    services.start()
    app.state.services = services
    scheduler = None
    if settings.backup_auto and settings.sqlite_path is not None:
        scheduler = BackupScheduler(settings)
        scheduler.start()
    app.state.backup_scheduler = scheduler
    telegram = bool(settings.telegram_bot_token and settings.telegram_chat_id)
    if telegram:
        notify_channels.register(TelegramChannel(settings.telegram_bot_token,
                                                 settings.telegram_chat_id))
    elif settings.telegram_bot_token or settings.telegram_chat_id:
        logger.warning("Telegram reports are off: set both TELEGRAM_BOT_TOKEN and "
                       "TELEGRAM_CHAT_ID in .env")
    try:
        yield
    finally:
        if telegram:
            notify_channels.unregister(TelegramChannel.name)
        if scheduler is not None:
            scheduler.stop()
        services.stop()
        logger.info("%s stopped", settings.app_name)
        dispose_engine()
        shutdown_logging()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )

    register_exception_handlers(app)
    # Stage 11.7: refuse cross-site changes (CSRF) and foreign Host names (DNS rebinding).
    app.middleware("http")(request_guard.middleware_for(settings))
    # Restore of a backup (stage 11.1): requests wait outside while the database is swapped.
    app.middleware("http")(maintenance.middleware)

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - started) * 1000
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.1f}"
        if not request.url.path.startswith("/static"):
            logger.info(
                "%s %s -> %s (%.1f ms)",
                request.method,
                redact(request.url.path),
                response.status_code,
                elapsed_ms,
            )
        return response

    app.include_router(health.router, prefix="/api")
    app.include_router(dashboard.router, prefix="/api")
    app.include_router(settings_routes.router, prefix="/api")
    app.include_router(geo.router, prefix="/api")
    app.include_router(categories.router, prefix="/api")
    app.include_router(discovery.router, prefix="/api")
    app.include_router(verification.router, prefix="/api")
    app.include_router(crm.router, prefix="/api")
    app.include_router(reports.router, prefix="/api")
    app.include_router(exports.router, prefix="/api")
    app.include_router(demo_studio.router, prefix="/api")
    app.include_router(scoring.router, prefix="/api")
    app.include_router(backups.router, prefix="/api")
    app.include_router(campaigns.router, prefix="/api")
    app.include_router(imports.router, prefix="/api")
    app.include_router(comms.router, prefix="/api")
    app.include_router(sequences.router, prefix="/api")
    app.include_router(sales.router, prefix="/api")
    app.include_router(publishing.router, prefix="/api")
    app.include_router(analytics.router, prefix="/api")
    app.include_router(workflow.router, prefix="/api")
    app.include_router(lead_finder.router)
    app.include_router(automation_pages.router)
    app.include_router(comms_pages.router)
    app.include_router(sequences_pages.router)
    app.include_router(sales_pages.router)
    app.include_router(verification_page.router)
    app.include_router(leads_page.router)
    app.include_router(reports_page.router)
    app.include_router(demo_studio_page.router)
    # Demo Studio 2.0 (stage 3): template library API and its files (old demos never use them)
    app.include_router(demo_library.router, prefix="/api")
    app.include_router(demo_library.files_router)
    # Client links /p/{token}: a separate router, read-only, outside /api.
    app.include_router(public_demo.router)
    app.include_router(pages.router)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()


