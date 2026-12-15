"""HTML pages rendered with Jinja2."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.navigation import NAV_ITEMS, NavItem
from app.core.templating import templates
from app.database.readiness import STAGE_11_4, tables_ready
from app.database.session import get_db
from app.services.crm.timeutil import TZ_COOKIE, offset_from_cookie
from app.services.dashboard import build_dashboard
from app.services.settings_store import get_ui_settings
from app.services.system import database_size_bytes, migration_state

router = APIRouter(include_in_schema=False)


def render(
    request: Request,
    db: Session,
    template: str,
    active: str,
    title: str,
    **context,
):
    settings = get_settings()
    try:
        # Stage 11.1 tables present? Pages and the Ctrl+K palette skip the new requests otherwise.
        schema_stage11 = tables_ready(db)
    except SQLAlchemyError:
        db.rollback()
        schema_stage11 = False
    try:
        # Stage 11.4: the notification bell only when migration 0011 is applied.
        notify_ready = tables_ready(db, STAGE_11_4)
    except SQLAlchemyError:
        db.rollback()
        notify_ready = False
    full_context = {
        "schema_stage11": schema_stage11,
        "notify_ready": notify_ready,
        "notify_poll_seconds": settings.notify_poll_seconds,
        "active": active,
        "page_title": title,
        "app_name": settings.app_name,
        "app_version": settings.app_version,
        "ui": get_ui_settings(db),
        **context,
    }
    return templates.TemplateResponse(request, template, full_context)


@router.get("/", response_class=HTMLResponse, name="page_dashboard")
def dashboard_page(request: Request, db: Session = Depends(get_db)):
    from app.services.scoring.service import ready as scoring_ready

    # Stage 12.3: counted with the browser's time zone (cookie), so dashboard.js does not
    # have to load the same numbers again.
    tz_offset = offset_from_cookie(request.cookies.get(TZ_COOKIE))
    dashboard = build_dashboard(db, tz_offset=tz_offset)
    try:
        stage11 = dashboard.crm is not None and scoring_ready(db)
    except SQLAlchemyError:
        db.rollback()
        stage11 = False
    return render(
        request, db, "dashboard.html", "dashboard", "Dashboard",
        dashboard=dashboard, stage11=stage11,
    )


@router.get("/settings", response_class=HTMLResponse, name="page_settings")
def settings_page(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    migrations, revision = migration_state(db)
    info = {
        "version": settings.app_version,
        "database_url": make_url(settings.effective_database_url).render_as_string(
            hide_password=True
        ),
        "db_size_bytes": database_size_bytes(settings.effective_database_url),
        "migrations": migrations,
        "revision": revision,
        "storage_dir": str(settings.storage_dir),
        "log_dir": str(settings.effective_log_dir),
    }
    return render(
        request, db, "settings.html", "settings", "Налаштування", info=info, tab="general"
    )


@router.get("/settings/geography", response_class=HTMLResponse, name="page_geography")
def geography_page(request: Request, db: Session = Depends(get_db)):
    return render(
        request, db, "geography.html", "settings", "Географія України", tab="geography"
    )


@router.get("/settings/categories", response_class=HTMLResponse, name="page_categories")
def categories_page(request: Request, db: Session = Depends(get_db)):
    return render(
        request, db, "categories.html", "settings", "Категорії бізнесу", tab="categories"
    )


@router.get("/settings/scoring", response_class=HTMLResponse, name="page_settings_scoring")
def scoring_page(request: Request, db: Session = Depends(get_db)):
    from app.services.scoring.service import UPGRADE_HINT

    return render(request, db, "settings_scoring.html", "settings", "Оцінка лідів", tab="scoring",
                  upgrade_hint=UPGRADE_HINT)


@router.get("/settings/backups", response_class=HTMLResponse, name="page_settings_backups")
def backups_page(request: Request, db: Session = Depends(get_db)):
    from app.services.backups.service import CONFIRM_WORD

    settings = get_settings()
    return render(request, db, "settings_backups.html", "settings", "Резервні копії",
                  tab="backups", confirm_word=CONFIRM_WORD,
                  sqlite=settings.sqlite_path is not None)


def _register_placeholder(item: NavItem) -> None:
    def handler(request: Request, db: Session = Depends(get_db)):
        return render(request, db, "placeholder.html", item.key, item.label, item=item)

    router.add_api_route(
        item.path,
        handler,
        methods=["GET"],
        response_class=HTMLResponse,
        name=f"page_{item.key}",
    )


for _item in NAV_ITEMS:
    if not _item.ready:
        _register_placeholder(_item)

