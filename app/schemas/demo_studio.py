"""Demo Studio API schemas (stages 9-10). The site_spec itself is validated by
app/services/demo_studio/spec.py (SiteSpec); here it travels as a plain JSON object."""
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.services.demo_studio.spec import DesignKey, TemplateKey


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DemoCreate(_In):
    business_id: int = Field(ge=1)
    # None = the template suggested for the business category.
    template: Optional[TemplateKey] = None
    design: DesignKey = "apple_glass"
    # Several design variants at once (one demo per design); overrides `design`.
    designs: Optional[list[DesignKey]] = Field(default=None, min_length=1, max_length=4)
    palette: Optional[str] = Field(default=None, max_length=40)
    title: Optional[str] = Field(default=None, max_length=200)


class GenerateIn(_In):
    business_id: int = Field(ge=1)
    template: Optional[TemplateKey] = None
    design: DesignKey = "apple_glass"
    palette: Optional[str] = Field(default=None, max_length=40)


class DemoUpdate(_In):
    title: str = Field(min_length=1, max_length=200)


class DuplicateIn(_In):
    title: Optional[str] = Field(default=None, max_length=200)


class SpecSave(_In):
    spec: dict[str, Any]
    # The revision the editor started from: a save over a newer one gets 409.
    revision: int = Field(ge=1)


class PreviewIn(_In):
    # None = the saved spec. `settle` shows every section at once (no entrance animations),
    # used when the editor re-renders while the user types.
    spec: Optional[dict[str, Any]] = None
    settle: bool = False
    # "preview" = the editor's page (hints "Додайте…"), "public" = what a client sees
    # (the client mode). editable adds the visual editing layer (preview mode only).
    mode: Literal["preview", "public"] = "preview"
    editable: bool = False


class RestoreIn(_In):
    # The revision the editor has: restoring over a newer save gets 409 stale_revision.
    revision: int = Field(ge=1)


class AddSectionIn(_In):
    spec: dict[str, Any]
    type: str = Field(min_length=1, max_length=40)
    after: Optional[str] = Field(default=None, max_length=40)
    title: Optional[str] = Field(default=None, max_length=60)


class RestyleIn(_In):
    spec: dict[str, Any]
    design: DesignKey
    palette: Optional[str] = Field(default=None, max_length=40)


class AssetOut(BaseModel):
    id: int
    url: str
    original_name: str
    mime: str
    size: int
    width: Optional[int] = None
    height: Optional[int] = None
    created_at: datetime


class DemoRow(BaseModel):
    id: int
    title: str
    business_id: int
    business_name: Optional[str] = None
    business_city: Optional[str] = None
    # False when the business was deleted (the demo keeps its own copy of the data).
    business_live: bool = True
    category_template: str
    template_label: str
    design_system: str
    design_label: str
    status: str
    status_label: str
    revision: int
    sections_total: int = 0
    sections_visible: int = 0
    assets_count: int = 0
    # Theme colours of the spec (a small swatch in the list).
    colors: dict[str, str] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class DemoList(BaseModel):
    items: list[DemoRow]
    total: int
    limit: int
    offset: int


class DemoDetail(DemoRow):
    site_spec: dict[str, Any]
    assets: list[AssetOut] = Field(default_factory=list)
    versions: int = 0
    initial_version_at: Optional[datetime] = None
    last_version_at: Optional[datetime] = None
    last_version_no: Optional[int] = None
    shared: bool = False


class VersionOut(BaseModel):
    version_no: int
    kind: str
    kind_label: str
    note: str = ""
    created_at: datetime
    revision: Optional[int] = None
    restored_from: Optional[int] = None
    design_system: Optional[str] = None
    design_label: Optional[str] = None
    sections_total: int = 0
    # The version has the same content as the saved working state.
    is_current: bool = False


class VersionList(BaseModel):
    items: list[VersionOut]
    limit: int
    revision: int


class RestoreOut(BaseModel):
    demo: "DemoRow"
    spec: dict[str, Any]
    # False: the version already equals the saved state (nothing written).
    changed: bool
    versions: list[VersionOut]


class ShareOut(BaseModel):
    active: bool
    url: Optional[str] = None
    created_at: Optional[datetime] = None
    disabled_at: Optional[datetime] = None
    # PUBLIC_BASE_URL is set: the link is built from it (else from the local address).
    external: bool = False
    base_url: str
    # The address is a loopback one: the link opens only on this computer.
    local_only: bool = True


class SaveOut(BaseModel):
    demo: DemoRow
    spec: dict[str, Any]


class SpecOut(BaseModel):
    spec: dict[str, Any]
    section_id: Optional[str] = None


class GenerateOut(BaseModel):
    spec: dict[str, Any]
    template: str
    suggested_template: Optional[str] = None
    # Contact values of the business that did not pass validation (not used in the spec).
    skipped: list[str] = Field(default_factory=list)


class BusinessDataOut(BaseModel):
    business_id: int
    business: dict[str, Any]
    description: str = ""
    category_name: Optional[str] = None
    suggested_template: Optional[str] = None
    skipped: list[str] = Field(default_factory=list)


class PreviewOut(BaseModel):
    html: str
    sections: list[str]
    skipped: list[str]


class TemplatesOut(BaseModel):
    items: list[dict[str, Any]]
    suggested: Optional[str] = None
    business_category: Optional[str] = None
