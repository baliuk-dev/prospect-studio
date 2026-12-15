"""Saved views of the lead list (stage 11.1) and the Ctrl+K quick search.

A view stores the lead list's query string. Only known parameters are kept (whitelist)
and every value is checked the same way as the list's own filters, so a stored view can
never inject anything into the page or the SQL. Up to 50 views, names unique without
regard to case.
"""
from typing import Optional
from urllib.parse import parse_qsl, urlencode

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models import Business, Category, SavedView, Tag
from app.models.crm import CrmStatus, Priority
from app.models.mixins import utcnow
from app.schemas.crm import (
    VIEW_QUERY_MAX,
    QuickLead,
    QuickSearchResult,
    SavedViewCreate,
    SavedViewOut,
    SavedViewUpdate,
    TagInfo,
)
from app.schemas.verification import STATUS_FILTERS
from app.services.crm import leads
from app.services.crm.common import live_conditions
from app.services.scoring import service as scoring

MAX_VIEWS = 50
MULTI = ("crm_status", "priority", "score_tier", "tag")
SINGLE = ("q", "website_status", "category_id", "city", "action", "interaction", "contact",
          "score_min", "sort", "job_id")
SORT_VALUES = {f"{key}:{direction}" for key in leads.SORTS for direction in ("asc", "desc")}


def _valid(key: str, value: str) -> bool:
    if len(value) > 255:
        return False
    if key == "q":
        return 0 < len(value) <= 100
    if key == "crm_status":
        return value in CrmStatus.ALL or value == leads.IN_WORK
    if key == "priority":
        return value in Priority.ALL
    if key == "website_status":
        return value in STATUS_FILTERS
    if key in ("category_id", "tag", "job_id"):
        return (value.isdigit() and int(value) >= 1) or (key == "tag" and value == "none")
    if key == "score_min":
        return value.isdigit() and 0 <= int(value) <= 100
    if key == "score_tier":
        return value in leads.SCORE_TIERS
    if key == "action":
        return value in leads.ACTIONS
    if key == "interaction":
        return value in leads.INTERACTIONS
    if key == "contact":
        return value in leads.CONTACT_FILTERS
    if key == "sort":
        return value in SORT_VALUES
    return key == "city" and bool(value.strip())


def clean_query(text: str) -> str:
    """Whitelisted, validated, re-encoded query string ("" = all leads)."""
    raw = (text or "").strip().lstrip("?")
    if len(raw) > VIEW_QUERY_MAX:
        raise ValidationAppError("Вигляд задано задовгим рядком фільтрів")
    pairs, seen = [], set()
    for key, value in parse_qsl(raw, keep_blank_values=False):
        value = value.strip()
        if key not in MULTI and key not in SINGLE:
            continue
        if key in SINGLE and key in seen:
            continue
        if not _valid(key, value) or (key, value) in pairs:
            continue
        seen.add(key)
        pairs.append((key, value))
    return urlencode(pairs)


def filters_from_query(text: str) -> tuple[leads.LeadFilters, str, str]:
    """LeadFilters + sort + direction of a stored (clean) query."""
    params: dict[str, list[str]] = {}
    for key, value in parse_qsl(clean_query(text)):
        params.setdefault(key, []).append(value)
    one = lambda key: (params.get(key) or [None])[0]  # noqa: E731
    tags = [int(v) for v in params.get("tag", []) if v.isdigit()]
    filters = leads.LeadFilters(
        q=one("q"), crm_status=params.get("crm_status", []), priority=params.get("priority", []),
        website_status=one("website_status"),
        category_id=int(one("category_id")) if one("category_id") else None,
        city=one("city"), action=one("action"), interaction=one("interaction"),
        contact=one("contact"), score_tier=params.get("score_tier", []),
        score_min=int(one("score_min")) if one("score_min") else None,
        tags=tags, untagged="none" in params.get("tag", []),
        job_id=int(one("job_id")) if one("job_id") else None,
    )
    sort, _, direction = (one("sort") or "updated:desc").partition(":")
    return filters, sort, direction or "asc"


def _out(view: SavedView, count: Optional[int] = None) -> SavedViewOut:
    return SavedViewOut(id=view.id, name=view.name, query=view.query, position=view.position,
                        pinned=view.pinned, count=count)


def count_view(db: Session, view: SavedView) -> Optional[int]:
    try:
        filters, _, _ = filters_from_query(view.query)
        return leads.count_leads(db, filters)  # stage 12.3: the list's reusable counters
    except Exception:  # noqa: BLE001 - a count is informative only
        db.rollback()
        return None


def list_views(db: Session, *, counts: bool = False) -> list[SavedViewOut]:
    scoring.ensure_ready(db)
    views = db.scalars(select(SavedView).order_by(SavedView.position, SavedView.id)).all()
    return [_out(v, count_view(db, v) if counts else None) for v in views]


def _get(db: Session, view_id: int) -> SavedView:
    view = db.get(SavedView, view_id)
    if view is None:
        raise NotFoundError("Вигляд не знайдено")
    return view


def _check_name(db: Session, name: str, exclude: Optional[int] = None) -> None:
    for view in db.scalars(select(SavedView)):
        if view.id != exclude and view.name.casefold() == name.casefold():
            raise ConflictError(f"Вигляд «{name}» уже є", code="view_exists")


def create_view(db: Session, data: SavedViewCreate) -> SavedViewOut:
    scoring.ensure_ready(db)
    if (db.scalar(select(func.count(SavedView.id))) or 0) >= MAX_VIEWS:
        raise ValidationAppError(f"Можна зберегти до {MAX_VIEWS} виглядів")
    _check_name(db, data.name)
    position = (db.scalar(select(func.max(SavedView.position))) or 0) + 1
    view = SavedView(name=data.name, query=clean_query(data.query), pinned=data.pinned,
                     position=position)
    db.add(view)
    db.commit()
    return _out(view, count_view(db, view))


def update_view(db: Session, view_id: int, data: SavedViewUpdate) -> SavedViewOut:
    scoring.ensure_ready(db)
    view = _get(db, view_id)
    if data.name is not None and data.name != view.name:
        _check_name(db, data.name, exclude=view.id)
        view.name = data.name
    if data.query is not None:
        view.query = clean_query(data.query)
    if data.pinned is not None:
        view.pinned = data.pinned
    view.updated_at = utcnow()
    db.commit()
    return _out(view, count_view(db, view))


def delete_view(db: Session, view_id: int) -> None:
    scoring.ensure_ready(db)
    db.delete(_get(db, view_id))
    db.commit()


def reorder(db: Session, ids: list[int]) -> list[SavedViewOut]:
    scoring.ensure_ready(db)
    views = {v.id: v for v in db.scalars(select(SavedView))}
    order = [i for i in ids if i in views] + sorted(i for i in views if i not in ids)
    for position, view_id in enumerate(order, start=1):
        views[view_id].position = position
    db.commit()
    return list_views(db)


# ---------- Ctrl+K ----------

def quick_search(db: Session, q: str, *, limit: int = 8) -> QuickSearchResult:
    text = (q or "").strip()
    if not text:
        return QuickSearchResult(ready=scoring.ready(db))
    condition = leads._search(text)  # same matching as the list's search field
    found = []
    if condition is not None:
        rows = db.execute(
            select(Business.id, Business.name, Business.city_name, Business.crm_status,
                   Category.name_uk)
            .outerjoin(Category, Category.id == Business.category_id)
            .where(*live_conditions(), condition)
            .order_by(Business.name_normalized, Business.id).limit(limit)).all()
        scores = scoring.scores_for(db, [r.id for r in rows])
        found = [QuickLead(id=r.id, name=r.name, city_name=r.city_name, category_name=r.name_uk,
                           crm_status=r.crm_status,
                           score=scores.get(r.id, (None, None))[0],
                           score_tier=scores.get(r.id, (None, None))[1]) for r in rows]
    if not scoring.ready(db):
        return QuickSearchResult(leads=found, ready=False)
    needle = text.casefold()
    views = [_out(v) for v in db.scalars(select(SavedView).order_by(SavedView.position))
             if needle in v.name.casefold()][:5]
    tags = [TagInfo(id=t.id, name=t.name, color=t.color or "gray")
            for t in db.scalars(select(Tag).order_by(Tag.name_normalized))
            if needle in t.name_normalized][:5]
    return QuickSearchResult(leads=found, views=views, tags=tags)
