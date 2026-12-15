"""Communications API (stage 11.3): profile, templates, arguments, compose / deep links,
one-click outreach log and the pre-contact brief. Nothing here sends a message."""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.routes.demo_studio import request_origin
from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.comms import (
    ArgumentIn,
    ArgumentKindValue,
    ArgumentOut,
    ArgumentUpdate,
    BriefOut,
    ComposeOut,
    OutreachCreate,
    OutreachOut,
    Profile,
    TemplateChannelValue,
    TemplateCheck,
    TemplateCheckOut,
    TemplateIn,
    TemplateOut,
    TemplateRecommendation,
    TemplateUpdate,
    VariableOut,
)
from app.schemas.crm import ChannelValue
from app.services.comms import (
    arguments,
    brief,
    outreach,
    profile,
    recommend,
    templates,
    variables,
)

router = APIRouter(tags=["communications"])


# ---------- profile ----------

@router.get("/comms/profile", response_model=Profile)
def get_profile(db: Session = Depends(get_db)) -> Profile:
    return profile.get_profile(db)


@router.put("/comms/profile", response_model=Profile)
def save_profile(data: Profile, db: Session = Depends(get_db)) -> Profile:
    return profile.save_profile(db, data)


# ---------- templates ----------

@router.get("/comms/variables", response_model=list[VariableOut])
def list_variables() -> list[VariableOut]:
    return variables.catalog()


@router.get("/comms/templates", response_model=list[TemplateOut])
def list_templates(channel: Optional[TemplateChannelValue] = None,
                   category_id: Optional[int] = Query(default=None, ge=1),
                   active: bool = False, db: Session = Depends(get_db)) -> list[TemplateOut]:
    return templates.list_templates(db, channel=channel, category_id=category_id,
                                    active_only=active)


@router.post("/comms/templates", response_model=TemplateOut, status_code=201)
def create_template(data: TemplateIn, db: Session = Depends(get_db)) -> TemplateOut:
    return templates.create_template(db, data)


@router.post("/comms/templates/check", response_model=TemplateCheckOut)
def check_template(data: TemplateCheck, request: Request,
                   db: Session = Depends(get_db)) -> TemplateCheckOut:
    return templates.check(db, data, get_settings(), request_origin(request))


@router.patch("/comms/templates/{template_id}", response_model=TemplateOut)
def update_template(template_id: int, data: TemplateUpdate,
                    db: Session = Depends(get_db)) -> TemplateOut:
    return templates.update_template(db, template_id, data)


@router.delete("/comms/templates/{template_id}", status_code=204)
def delete_template(template_id: int, db: Session = Depends(get_db)) -> Response:
    templates.delete_template(db, template_id)
    return Response(status_code=204)


# ---------- arguments ----------

@router.get("/comms/arguments", response_model=list[ArgumentOut])
def list_arguments(category_id: Optional[int] = Query(default=None, ge=1),
                   kind: Optional[ArgumentKindValue] = None, only_category: bool = False,
                   db: Session = Depends(get_db)) -> list[ArgumentOut]:
    return arguments.list_arguments(db, category_id=category_id, kind=kind,
                                    only_category=only_category)


@router.post("/comms/arguments", response_model=ArgumentOut, status_code=201)
def create_argument(data: ArgumentIn, db: Session = Depends(get_db)) -> ArgumentOut:
    return arguments.create_argument(db, data)


@router.patch("/comms/arguments/{argument_id}", response_model=ArgumentOut)
def update_argument(argument_id: int, data: ArgumentUpdate,
                    db: Session = Depends(get_db)) -> ArgumentOut:
    return arguments.update_argument(db, argument_id, data)


@router.delete("/comms/arguments/{argument_id}", status_code=204)
def delete_argument(argument_id: int, db: Session = Depends(get_db)) -> Response:
    arguments.delete_argument(db, argument_id)
    return Response(status_code=204)


# ---------- a lead: compose, outreach, brief ----------

@router.get("/crm/leads/{business_id}/compose", response_model=ComposeOut)
def compose(business_id: int, request: Request, channel: Optional[ChannelValue] = None,
            template_id: Optional[int] = Query(default=None, ge=1),
            demo_id: Optional[int] = Query(default=None, ge=1),
            db: Session = Depends(get_db)) -> ComposeOut:
    """demo_id (stage 12.2, Demo Studio → «Надіслати клієнту»): {{demo_link}} is the link
    of that demo of the lead (by default — the lead's latest published demo)."""
    return templates.compose(db, business_id, get_settings(), request_origin(request),
                             template_id=template_id, channel=channel, demo_id=demo_id)


@router.get("/crm/leads/{business_id}/recommendation", response_model=TemplateRecommendation)
def get_recommendation(business_id: int, request: Request,
                       intent: Optional[str] = Query(default=None,
                                                     pattern="^(intro|demo_ready|follow_up)$"),
                       demo_id: Optional[int] = Query(default=None, ge=1),
                       db: Session = Depends(get_db)) -> TemplateRecommendation:
    """Stage 12.2: the template that fits the lead now and why (read only, nothing is sent)."""
    return recommend.recommend(db, business_id, get_settings(), request_origin(request),
                               intent=intent, demo_id=demo_id)


@router.post("/crm/leads/{business_id}/outreach", response_model=OutreachOut,
             status_code=201)
def log_outreach(business_id: int, data: OutreachCreate, request: Request,
                 db: Session = Depends(get_db)) -> OutreachOut:
    return outreach.log_outreach(db, business_id, data, get_settings(),
                                 request_origin(request))


@router.get("/crm/leads/{business_id}/brief", response_model=BriefOut)
def get_brief(business_id: int, request: Request,
              db: Session = Depends(get_db)) -> BriefOut:
    return brief.build_brief(db, business_id, get_settings(), request_origin(request))
