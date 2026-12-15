"""«Ліди» pages (stage 7, «Leads Database» before 12.2): the lead list, the agenda, the card."""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes.pages import render
from app.database.session import get_db
from app.models import Category
from app.models.business import ContactType
from app.models.communications import Channel, Direction, Outcome, TemplateChannel
from app.models.crm import CrmStatus, InteractionKind, Priority
from app.models.scoring import ScoreTier
from app.models.sequences import EnrollmentStatus, StopReason
from app.models.verification import WebsiteStatus
from app.services.comms.common import VERSION as COMMS_VERSION
from app.services.comms.common import WHAT as COMMS_WHAT
from app.services.comms.common import ready as comms_ready
from app.services.comms.outreach import FUNNEL, INBOUND_OUTCOMES, SUGGEST
from app.services.crm.activity import CONTACT_LABELS
from app.services.crm.tags import TAG_COLOR_LABELS
from app.services.sales.common import VERSION as SALES_VERSION
from app.services.sales.common import WHAT as SALES_WHAT
from app.services.sales.common import ready as sales_ready
from app.services.schema_guard import upgrade_hint
from app.services.scoring import service as scoring
from app.services.sequences.common import VERSION as SEQUENCES_VERSION
from app.services.sequences.common import WHAT as SEQUENCES_WHAT
from app.services.sequences.common import ready as sequences_ready

router = APIRouter(include_in_schema=False)

WEBSITE_LABELS = {**WebsiteStatus.LABELS, "UNCHECKED": WebsiteStatus.UNCHECKED_LABEL}


def crm_meta(db: Session) -> dict:
    """Labels and choices for the CRM pages: one source of truth with the models."""
    try:
        categories = [
            {"id": row.id, "name": row.name_uk}
            for row in db.scalars(select(Category).order_by(Category.sort_order,
                                                            Category.name_uk))
        ]
    except SQLAlchemyError:  # migrations not applied yet: the page still opens
        db.rollback()
        categories = []
    try:
        stage11 = scoring.ready(db)
    except SQLAlchemyError:
        db.rollback()
        stage11 = False
    return {
        "statuses": [{"key": key, "label": CrmStatus.LABELS[key]} for key in CrmStatus.ALL],
        "in_work": list(CrmStatus.IN_WORK),
        "priorities": [{"key": key, "label": Priority.LABELS[key]} for key in Priority.ALL],
        "kinds": [{"key": key, "label": InteractionKind.LABELS[key]}
                  for key in InteractionKind.ALL],
        "contact_types": [{"key": key, "label": CONTACT_LABELS[key]} for key in ContactType.ALL],
        "website": WEBSITE_LABELS,
        "categories": categories,
        # Stage 11.1: scores, tags and saved views (False until migration 0008 is applied).
        "stage11": stage11,
        "upgrade_hint": scoring.UPGRADE_HINT,
        "tiers": [{"key": key, "label": ScoreTier.LABELS[key]} for key in ScoreTier.ALL],
        "tag_colors": [{"key": key, "label": label} for key, label in TAG_COLOR_LABELS.items()],
        # Stage 11.3: communications (False until migration 0010 is applied).
        "comms": comms_ready(db),
        "comms_hint": upgrade_hint(COMMS_VERSION, COMMS_WHAT),
        "channels": [{"key": key, "label": Channel.LABELS[key]} for key in Channel.ALL],
        "written_channels": list(Channel.WRITTEN),
        "template_channels": [{"key": key, "label": TemplateChannel.LABELS[key]}
                              for key in TemplateChannel.ALL],
        "directions": [{"key": key, "label": Direction.LABELS[key]} for key in Direction.ALL],
        "outcomes": [{"key": key, "label": Outcome.LABELS[key]} for key in Outcome.ALL],
        "inbound_outcomes": list(INBOUND_OUTCOMES),
        "outcome_status": SUGGEST,
        "funnel": list(FUNNEL),
        # Stage 11.4: sequences and notifications (False until migration 0011 is applied).
        "sequences": sequences_ready(db),
        "sequences_hint": upgrade_hint(SEQUENCES_VERSION, SEQUENCES_WHAT),
        "enrollment_statuses": [{"key": key, "label": EnrollmentStatus.LABELS[key]}
                                for key in EnrollmentStatus.ALL],
        "stop_reasons": [{"key": key, "label": StopReason.LABELS[key]}
                         for key in StopReason.ALL],
        # Stage 11.5: deals and proposals (False until migration 0012 is applied).
        "sales": sales_ready(db),
        "sales_hint": upgrade_hint(SALES_VERSION, SALES_WHAT),
    }


def meta_json(db: Session) -> Markup:
    # JSON inside <script type="application/json">: "<" is escaped so the data cannot
    # close the script element.
    text = json.dumps(crm_meta(db), ensure_ascii=False).replace("<", "\\u003c")
    return Markup(text)


@router.get("/leads", response_class=HTMLResponse, name="page_leads")
def leads_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "leads.html", "leads", "Ліди", tab="leads",
                  meta_json=meta_json(db))


@router.get("/leads/agenda", response_class=HTMLResponse, name="page_leads_agenda")
def agenda_page(request: Request, db: Session = Depends(get_db)):
    return render(request, db, "agenda.html", "leads", "Заплановані дії", tab="agenda",
                  meta_json=meta_json(db))


@router.get("/leads/{business_id}", response_class=HTMLResponse, name="page_lead_card")
def lead_card_page(business_id: int, request: Request, db: Session = Depends(get_db)):
    return render(request, db, "lead_card.html", "leads", "Картка ліда",
                  business_id=business_id, meta_json=meta_json(db))
