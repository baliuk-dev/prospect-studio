"""Reports (stage 8): response models of /api/reports.

share = count / total of the same report section (0..1), None when the total is 0
(a share of nothing is unknown, not 0 %).
"""
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel


class ShareItem(BaseModel):
    key: str
    label: str
    count: int
    share: Optional[float] = None


class PeriodOut(BaseModel):
    key: str
    label: str
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    tz_offset: int
    zone: str


class AppliedFilter(BaseModel):
    label: str
    value: str


class Overview(BaseModel):
    total: int
    new: int
    in_work: int
    interested: int
    clients: int
    rejected: int
    do_not_contact: int
    with_contacts: int
    without_contacts: int
    confirmed_no_website: int
    website_found: int
    uncertain: int


class Funnel(BaseModel):
    total: int
    statuses: list[ShareItem]
    priorities: list[ShareItem]
    in_work: int
    clients: int
    rejected: int


class NamedCount(BaseModel):
    name: str
    count: int


class CityItem(BaseModel):
    name: Optional[str] = None  # None = the city is not known for these leads
    region: Optional[str] = None
    count: int
    share: Optional[float] = None
    top_categories: list[NamedCount] = []


class RegionItem(BaseModel):
    name: Optional[str] = None  # None = the region is not known
    count: int
    share: Optional[float] = None
    cities: int


class Geography(BaseModel):
    total: int
    cities: list[CityItem]
    cities_total: int           # distinct known (city, region) pairs
    other_cities_leads: int     # leads in known cities beyond the list
    unknown_city: int
    regions: list[RegionItem]
    unknown_region: int


class CategoryItem(BaseModel):
    id: Optional[int] = None  # None = no category
    name: str
    count: int
    share: Optional[float] = None
    statuses: dict[str, int]


class Categories(BaseModel):
    total: int
    items: list[CategoryItem]
    empty_categories: int  # categories without leads (not listed)


class WebsiteItem(BaseModel):
    key: str
    label: str
    status: Optional[str] = None  # businesses.website_status (None = not checked)
    manual: bool
    count: int
    share: Optional[float] = None


class Websites(BaseModel):
    total: int
    items: list[WebsiteItem]
    website_found: int
    manual_decisions: int
    checked: int
    unchecked: int


class ContactsReport(BaseModel):
    total: int
    with_phone: int
    with_email: int
    with_social: int
    with_multiple: int
    with_any: int
    without: int
    contacts_total: int
    by_type: list[ShareItem]


class Activity(BaseModel):
    interactions_total: int
    by_kind: list[ShareItem]
    calls: int
    messages: int
    meetings: int
    notes: int
    reminders_created: int
    reminders_done: int
    reminders_closed_dnc: int
    reminders_active: int    # now, not limited by the period
    reminders_overdue: int   # now, not limited by the period
    status_changes: int
    status_changes_to: list[ShareItem]


class TimelinePoint(BaseModel):
    start: date
    label: str
    leads_created: int
    interactions: int
    status_changes: int


class Timeline(BaseModel):
    bucket: Optional[str] = None  # day / week / month / year; None = no data
    points: list[TimelinePoint]


class ReportOut(BaseModel):
    generated_at: datetime
    period: PeriodOut
    filters: list[AppliedFilter]
    overview: Overview
    funnel: Funnel
    geography: Geography
    categories: Categories
    websites: Websites
    contacts: ContactsReport
    activity: Activity
    timeline: Timeline
    notes: list[str]


class CityOption(BaseModel):
    name: str
    region: Optional[str] = None
    count: int


class PeriodOption(BaseModel):
    key: str
    label: str


class ReportOptions(BaseModel):
    regions: list[NamedCount]
    cities: list[CityOption]
    periods: list[PeriodOption]
