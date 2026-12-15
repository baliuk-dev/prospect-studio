from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class DiscoveryJobCreate(BaseModel):
    place_ids: list[int] = Field(default_factory=list, max_length=500)
    category_ids: list[int] = Field(min_length=1, max_length=50)
    all_ukraine: bool = False

    @field_validator("place_ids", "category_ids")
    @classmethod
    def _unique_positive(cls, values: list[int]) -> list[int]:
        if any(value < 1 for value in values):
            raise ValueError("Ідентифікатори мають бути додатними")
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def _where(self):
        if not self.all_ukraine and not self.place_ids:
            raise ValueError("Обери хоча б один населений пункт або режим «Уся Україна»")
        if self.all_ukraine:
            self.place_ids = []
        return self


class JobOut(BaseModel):
    id: int
    type: str
    status: str
    title: Optional[str]
    progress_total: int
    progress_done: int
    percent: int
    found_count: int
    processed_count: int
    duplicate_count: int
    error_count: int
    attempts: int
    error_message: Optional[str]
    cancel_requested: bool
    pause_requested: bool
    can_pause: bool
    can_resume: bool
    can_cancel: bool
    created_at: Optional[datetime]
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    heartbeat_at: Optional[datetime]


class JobListResponse(BaseModel):
    items: list[JobOut]
    total: int


class JobEventOut(BaseModel):
    id: int
    level: str
    message: str
    source: Optional[str]
    created_at: Optional[datetime]


class ContactOut(BaseModel):
    type: str
    value: str
    is_primary: bool


class BusinessBrief(BaseModel):
    id: int
    name: str
    category_name: Optional[str]
    city_name: Optional[str]
    region_name: Optional[str]
    address: Optional[str]
    lat: Optional[float]
    lon: Optional[float]
    website_url: Optional[str]
    source_urls: list[str]
    contacts: list[ContactOut]
    created_at: Optional[datetime]


class BusinessListResponse(BaseModel):
    items: list[BusinessBrief]
    total: int
    limit: int
    offset: int


class DuplicateOut(BaseModel):
    id: int
    score: float
    reasons: list[dict]
    status: str
    business_a: BusinessBrief
    business_b: BusinessBrief
    created_at: Optional[datetime]


class DuplicateListResponse(BaseModel):
    items: list[DuplicateOut]
    total: int
    limit: int
    offset: int


class MergeRequest(BaseModel):
    keep_id: Optional[int] = Field(default=None, ge=1)

