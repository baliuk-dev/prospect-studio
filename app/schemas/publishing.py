"""Public demos and client feedback (stage 11.6): API models."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.config import valid_base_url
from app.schemas.crm import CrmStatusValue

FeedbackStatusValue = Literal["NEW", "ACCEPTED", "SPAM"]


class PublishingSettings(BaseModel):
    """app_settings "publishing": the address clients open, entered in the app (a quick
    tunnel address changes on every start). PUBLIC_DEMO_BASE_URL in .env wins."""

    base_url: Optional[str] = Field(default=None, max_length=300)

    @field_validator("base_url", mode="before")
    @classmethod
    def _base_url(cls, value):
        if value is None:
            return None
        text = str(value).strip().rstrip("/")
        if not text:
            return None
        if not valid_base_url(text):
            raise ValueError("Адреса має бути на кшталт https://name.trycloudflare.com "
                             "(http або https, без параметрів)")
        return text


class ServerStatus(BaseModel):
    running: bool
    local_address: str
    base_url: str
    source: Literal["env", "settings", "local"]
    external: bool
    feedback_enabled: bool
    site_dir: str
    command: str


class PublicationOut(BaseModel):
    demo_site_id: int
    state: Literal["none", "published", "unpublished"]
    url: Optional[str] = None
    published_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    unpublished_at: Optional[datetime] = None
    feedback_enabled: bool = True
    outdated: bool = False
    files_present: bool = False
    views_count: int = 0
    last_viewed_at: Optional[datetime] = None
    feedback_new: int = 0
    feedback_total: int = 0
    blocked_reason: Optional[str] = None
    server: ServerStatus
    # Stage 12.2: the lead of the demo and the link that goes to the client (the stage 12.1
    # resolver): «Надіслати клієнту» is active only when it is a link a client can open.
    business_id: Optional[int] = None
    client_link: Optional["ClientLinkOut"] = None


class PublishIn(BaseModel):
    feedback_enabled: bool = True


class PublicationPatch(BaseModel):
    feedback_enabled: bool


class PublicationRow(BaseModel):
    demo_site_id: int
    demo_title: str
    business_id: int
    business_name: str
    url: str
    published_at: datetime
    updated_at: datetime
    outdated: bool
    feedback_enabled: bool
    views_count: int
    last_viewed_at: Optional[datetime] = None
    feedback_new: int = 0


class PublicationList(BaseModel):
    items: list[PublicationRow]
    server: ServerStatus


class FeedbackOut(BaseModel):
    id: int
    business_id: int
    business_name: str
    crm_status: str
    demo_site_id: Optional[int] = None
    demo_title: Optional[str] = None
    reaction: str
    reaction_label: str
    comment: Optional[str] = None
    name: Optional[str] = None
    contact: Optional[str] = None
    received_at: datetime
    imported_at: datetime
    status: str
    reviewed_at: Optional[datetime] = None
    interaction_id: Optional[int] = None
    outcome: str
    suggested_status: Optional[str] = None


class FeedbackList(BaseModel):
    items: list[FeedbackOut]
    total: int
    counts: dict[str, int]
    imported: int = 0


class FeedbackAccept(BaseModel):
    # Change the CRM status at the same time (the person's explicit choice).
    crm_status: Optional[CrmStatusValue] = None


class ImportOut(BaseModel):
    feedback: int = 0
    views: int = 0
    removed_sites: int = 0


ClientLinkState = Literal["ready", "local_only", "not_published", "no_demo"]


class ClientLinkOut(BaseModel):
    """The one demo link that goes to the client (stage 12.1): {{demo_link}}, the brief and
    the proposal use the same answer. url is set only for an address a client can open."""

    state: ClientLinkState
    url: Optional[str] = None
    kind: Optional[Literal["publication", "share"]] = None
    demo_id: Optional[int] = None
    demo_title: Optional[str] = None
    # The demo was saved after the publication: the client sees the previous version.
    outdated: bool = False
    published_at: Optional[datetime] = None
    # A link that exists but opens only on this computer (never given to the client).
    local_url: Optional[str] = None
    label: str
    hint: Optional[str] = None


PublicationOut.model_rebuild()
