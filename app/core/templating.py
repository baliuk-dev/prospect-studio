"""Jinja2 environment shared by all page routes."""
from typing import Optional

from fastapi.templating import Jinja2Templates

from app.core.config import BASE_DIR
from app.core.navigation import NAV_ITEMS

FRONTEND_DIR = BASE_DIR / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"

templates = Jinja2Templates(directory=str(FRONTEND_DIR / "templates"))


def format_filesize(value: Optional[int]) -> str:
    if value is None:
        return "—"
    size = float(value)
    for unit in ("Б", "КБ", "МБ"):
        if size < 1024:
            return f"{int(size)} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} ГБ"


def format_number(value: Optional[int]) -> str:
    if value is None:
        return "—"
    return f"{value:,}".replace(",", "\u00a0")


templates.env.filters["filesize"] = format_filesize
templates.env.filters["number"] = format_number
templates.env.globals["nav_items"] = NAV_ITEMS

