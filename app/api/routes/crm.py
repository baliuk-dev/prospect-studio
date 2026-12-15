"""CRM & Leads Database API (stage 7).

Website verification of selected leads is not repeated here: the lead list starts it
with the existing POST /api/verification/jobs.
"""
import re
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.errors import ValidationAppError
from app.database.session import get_db
from app.models.crm import CrmStatus, Priority
from app.schemas.crm import (
    ActivityOut,
    AgendaResponse,
    BulkPriority,
    BulkReminder,
    BulkReminderResult,
    BulkResult,
    BulkStatus,
    BulkTags,
    ContactCreate,
    ContactOut,
    ContactUpdate,
    CrmSummary,
    InteractionCreate,
    InteractionOut,
    InteractionUpdate,
    LeadCreate,
    LeadDetail,
    LeadIdsResponse,
    LeadList,
    LeadTagAdd,
    LeadUpdate,
    QuickSearchResult,
    ReminderCreate,
    ReminderOut,
    ReminderUpdate,
    SavedViewCreate,
    SavedViewOrder,
    SavedViewOut,
    SavedViewUpdate,
    TagCreate,
    TagInfo,
    TagOut,
    TagUpdate,
)
from app.schemas.verification import STATUS_FILTERS
from app.services.crm import activity, contacts, interactions, leads, reminders, tags, views
from app.services.crm.common import get_lead
from app.services.crm.stats import crm_summary
from app.services.crm.timeutil import MAX_OFFSET

router = APIRouter(prefix="/crm", tags=["crm"])


def _pattern(values) -> str:
    return "^(" + "|".join(values) + ")$"


_CRM_STATUS = re.compile(_pattern((*CrmStatus.ALL, leads.IN_WORK)))
_PRIORITY = re.compile(_pattern(Priority.ALL))
_SCORE_TIER = re.compile(_pattern(leads.SCORE_TIERS))
_TAG = re.compile(r"^(none|[1-9][0-9]{0,9})$")
_WEBSITE = _pattern(STATUS_FILTERS)


def lead_filters(
    q: Optional[str] = Query(default=None, max_length=100),
    crm_status: Optional[list[str]] = Query(default=None),
    priority: Optional[list[str]] = Query(default=None),
    website_status: Optional[str] = Query(default=None, pattern=_WEBSITE),
    category_id: Optional[int] = Query(default=None, ge=1),
    city: Optional[str] = Query(default=None, max_length=255),
    action: Optional[str] = Query(default=None, pattern=_pattern(leads.ACTIONS)),
    interaction: Optional[str] = Query(default=None, pattern=_pattern(leads.INTERACTIONS)),
    contact: Optional[str] = Query(default=None, pattern=_pattern(leads.CONTACT_FILTERS)),
    tz_offset: Optional[int] = Query(default=None, ge=-MAX_OFFSET, le=MAX_OFFSET),
    region: Optional[str] = Query(default=None, max_length=255),
    score_tier: Optional[list[str]] = Query(default=None, max_length=10),
    score_min: Optional[int] = Query(default=None, ge=0, le=100),
    tag: Optional[list[str]] = Query(default=None, max_length=50),
    job_id: Optional[int] = Query(default=None, ge=1, le=2147483647),
) -> leads.LeadFilters:
    for value in crm_status or []:
        if not _CRM_STATUS.match(value):
            raise ValidationAppError(f"Невідомий CRM-статус: {value}")
    for value in priority or []:
        if not _PRIORITY.match(value):
            raise ValidationAppError(f"Невідомий пріоритет: {value}")
    for value in score_tier or []:
        if not _SCORE_TIER.match(value):
            raise ValidationAppError(f"Невідома група оцінки: {value}")
    for value in tag or []:
        if not _TAG.match(value):
            raise ValidationAppError(f"Невідома мітка: {value}")
    return leads.LeadFilters(
        q=q, crm_status=list(crm_status or []), priority=list(priority or []),
        website_status=website_status, category_id=category_id, city=city or None,
        action=action, interaction=interaction, contact=contact, tz_offset=tz_offset,
        region=region or None, score_tier=list(dict.fromkeys(score_tier or [])),
        score_min=score_min,
        tags=list(dict.fromkeys(int(v) for v in tag or [] if v != "none")),
        untagged="none" in (tag or []),
        job_id=job_id,
    )


# ---------- leads ----------

@router.get("/leads", response_model=LeadList)
def list_leads(
    filters: leads.LeadFilters = Depends(lead_filters),
    sort: str = Query(default="updated", pattern=_pattern(leads.SORTS)),
    direction: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> LeadList:
    return leads.list_leads(db, filters, sort=sort, direction=direction, limit=limit,
                            offset=offset)


@router.get("/leads/ids", response_model=LeadIdsResponse)
def lead_ids(filters: leads.LeadFilters = Depends(lead_filters),
             sort: Optional[str] = Query(default=None, pattern=_pattern(leads.SORTS)),
             direction: str = Query(default="asc", pattern="^(asc|desc)$"),
             skip_dnc: bool = False,
             db: Session = Depends(get_db)) -> LeadIdsResponse:
    """Without sort: by id (bulk actions). With sort: the list's order (the lead queue)."""
    return leads.lead_ids(db, filters, sort=sort, direction=direction, skip_dnc=skip_dnc)


@router.get("/cities", response_model=list[str])
def cities(db: Session = Depends(get_db)) -> list[str]:
    return leads.cities(db)


@router.post("/leads", response_model=LeadDetail, status_code=201)
def create_lead(data: LeadCreate, db: Session = Depends(get_db)) -> LeadDetail:
    return leads.create_lead(db, data)


@router.get("/leads/{business_id}", response_model=LeadDetail)
def read_lead(business_id: int, db: Session = Depends(get_db)) -> LeadDetail:
    return leads.lead_detail(db, business_id)


@router.patch("/leads/{business_id}", response_model=LeadDetail)
def update_lead(business_id: int, data: LeadUpdate,
                db: Session = Depends(get_db)) -> LeadDetail:
    return leads.update_lead(db, business_id, data)


@router.get("/leads/{business_id}/history", response_model=list[ActivityOut])
def lead_history(
    business_id: int,
    field: Optional[str] = Query(default=None, pattern="^(crm_status|priority)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ActivityOut]:
    get_lead(db, business_id)
    return activity.business_activity(db, business_id, field=field, limit=limit, offset=offset)


@router.post("/leads/bulk/status", response_model=BulkResult)
def bulk_status(data: BulkStatus, db: Session = Depends(get_db)) -> BulkResult:
    return leads.bulk_status(db, data.business_ids, data.crm_status)


@router.post("/leads/bulk/priority", response_model=BulkResult)
def bulk_priority(data: BulkPriority, db: Session = Depends(get_db)) -> BulkResult:
    return leads.bulk_priority(db, data.business_ids, data.priority)


@router.post("/leads/bulk/reminder", response_model=BulkReminderResult)
def bulk_reminder(data: BulkReminder, db: Session = Depends(get_db)) -> BulkReminderResult:
    return leads.bulk_reminder(db, data.business_ids, data.due_at, data.text,
                               tz_offset=data.tz_offset)


@router.post("/leads/bulk/tags", response_model=BulkResult)
def bulk_tags(data: BulkTags, db: Session = Depends(get_db)) -> BulkResult:
    return tags.bulk(db, data.business_ids, data.tag_id, data.action)


# ---------- tags (stage 11.1) ----------

@router.get("/tags", response_model=list[TagInfo])
def list_tags(db: Session = Depends(get_db)) -> list[TagInfo]:
    return tags.list_tags(db)


@router.post("/tags", response_model=TagInfo, status_code=201)
def create_tag(data: TagCreate, db: Session = Depends(get_db)) -> TagInfo:
    tag = tags.create_tag(db, data)
    return TagInfo(id=tag.id, name=tag.name, color=tag.color, leads=0,
                   created_at=tag.created_at)


@router.patch("/tags/{tag_id}", response_model=TagInfo)
def update_tag(tag_id: int, data: TagUpdate, db: Session = Depends(get_db)) -> TagInfo:
    return tags.update_tag(db, tag_id, data)


@router.delete("/tags/{tag_id}", status_code=204)
def delete_tag(tag_id: int, db: Session = Depends(get_db)) -> Response:
    tags.delete_tag(db, tag_id)
    return Response(status_code=204)


@router.post("/leads/{business_id}/tags", response_model=list[TagOut])
def add_lead_tag(business_id: int, data: LeadTagAdd,
                 db: Session = Depends(get_db)) -> list[TagOut]:
    return tags.add_to_lead(db, business_id, data)


@router.delete("/leads/{business_id}/tags/{tag_id}", response_model=list[TagOut])
def remove_lead_tag(business_id: int, tag_id: int,
                    db: Session = Depends(get_db)) -> list[TagOut]:
    return tags.remove_from_lead(db, business_id, tag_id)


# ---------- saved views and Ctrl+K (stage 11.1) ----------

@router.get("/views", response_model=list[SavedViewOut])
def list_views(counts: bool = Query(default=False),
               db: Session = Depends(get_db)) -> list[SavedViewOut]:
    return views.list_views(db, counts=counts)


@router.post("/views", response_model=SavedViewOut, status_code=201)
def create_view(data: SavedViewCreate, db: Session = Depends(get_db)) -> SavedViewOut:
    return views.create_view(db, data)


@router.put("/views/order", response_model=list[SavedViewOut])
def reorder_views(data: SavedViewOrder, db: Session = Depends(get_db)) -> list[SavedViewOut]:
    return views.reorder(db, data.ids)


@router.patch("/views/{view_id}", response_model=SavedViewOut)
def update_view(view_id: int, data: SavedViewUpdate,
                db: Session = Depends(get_db)) -> SavedViewOut:
    return views.update_view(db, view_id, data)


@router.delete("/views/{view_id}", status_code=204)
def delete_view(view_id: int, db: Session = Depends(get_db)) -> Response:
    views.delete_view(db, view_id)
    return Response(status_code=204)


@router.get("/quick-search", response_model=QuickSearchResult)
def quick_search(q: str = Query(default="", max_length=100),
                 db: Session = Depends(get_db)) -> QuickSearchResult:
    return views.quick_search(db, q)


# ---------- contacts ----------

@router.get("/leads/{business_id}/contacts", response_model=list[ContactOut])
def list_contacts(business_id: int, db: Session = Depends(get_db)) -> list[ContactOut]:
    get_lead(db, business_id)
    return contacts.list_contacts(db, business_id)


@router.post("/leads/{business_id}/contacts", response_model=ContactOut, status_code=201)
def add_contact(business_id: int, data: ContactCreate,
                db: Session = Depends(get_db)) -> ContactOut:
    return contacts.add_contact(db, business_id, data)


@router.patch("/contacts/{contact_id}", response_model=ContactOut)
def update_contact(contact_id: int, data: ContactUpdate,
                   db: Session = Depends(get_db)) -> ContactOut:
    return contacts.update_contact(db, contact_id, data)


@router.delete("/contacts/{contact_id}", status_code=204)
def delete_contact(contact_id: int, db: Session = Depends(get_db)) -> Response:
    contacts.delete_contact(db, contact_id)
    return Response(status_code=204)


# ---------- interactions ----------

@router.get("/leads/{business_id}/interactions", response_model=list[InteractionOut])
def list_interactions(business_id: int,
                      db: Session = Depends(get_db)) -> list[InteractionOut]:
    get_lead(db, business_id)
    return interactions.list_interactions(db, business_id)


@router.post("/leads/{business_id}/interactions", response_model=InteractionOut,
             status_code=201)
def add_interaction(business_id: int, data: InteractionCreate,
                    db: Session = Depends(get_db)) -> InteractionOut:
    return interactions.add_interaction(db, business_id, data)


@router.patch("/interactions/{interaction_id}", response_model=InteractionOut)
def update_interaction(interaction_id: int, data: InteractionUpdate,
                       db: Session = Depends(get_db)) -> InteractionOut:
    return interactions.update_interaction(db, interaction_id, data)


@router.delete("/interactions/{interaction_id}", status_code=204)
def delete_interaction(interaction_id: int, db: Session = Depends(get_db)) -> Response:
    interactions.delete_interaction(db, interaction_id)
    return Response(status_code=204)


# ---------- reminders ----------

@router.get("/reminders", response_model=AgendaResponse)
def agenda(
    scope: str = Query(default="today", pattern=_pattern(reminders.SCOPES)),
    days: int = Query(default=7, ge=1, le=reminders.MAX_DAYS),
    tz_offset: Optional[int] = Query(default=None, ge=-MAX_OFFSET, le=MAX_OFFSET),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> AgendaResponse:
    return reminders.agenda(db, scope=scope, tz_offset=tz_offset, days=days, limit=limit,
                            offset=offset)


@router.get("/leads/{business_id}/reminders", response_model=list[ReminderOut])
def list_reminders(business_id: int, db: Session = Depends(get_db)) -> list[ReminderOut]:
    get_lead(db, business_id)
    return reminders.list_reminders(db, business_id)


@router.post("/leads/{business_id}/reminders", response_model=ReminderOut, status_code=201)
def add_reminder(business_id: int, data: ReminderCreate,
                 db: Session = Depends(get_db)) -> ReminderOut:
    return reminders.add_reminder(db, business_id, data)


@router.patch("/reminders/{reminder_id}", response_model=ReminderOut)
def update_reminder(reminder_id: int, data: ReminderUpdate,
                    db: Session = Depends(get_db)) -> ReminderOut:
    return reminders.update_reminder(db, reminder_id, data)


@router.delete("/reminders/{reminder_id}", status_code=204)
def delete_reminder(reminder_id: int, db: Session = Depends(get_db)) -> Response:
    reminders.delete_reminder(db, reminder_id)
    return Response(status_code=204)


# ---------- summary ----------

@router.get("/summary", response_model=CrmSummary)
def summary(
    tz_offset: Optional[int] = Query(default=None, ge=-MAX_OFFSET, le=MAX_OFFSET),
    db: Session = Depends(get_db),
) -> CrmSummary:
    return crm_summary(db, tz_offset=tz_offset)
