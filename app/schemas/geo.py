from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class GeoNode(BaseModel):
    id: int
    code: str
    name: str
    level: int
    category: Optional[str]
    category_label: str


class GeoPlaceBrief(GeoNode):
    region_name: Optional[str] = None
    raion_name: Optional[str] = None
    hromada_name: Optional[str] = None


class GeoPlaceDetail(GeoNode):
    name_en: Optional[str]
    is_active: bool
    ancestors: list[GeoNode]
    children_count: int


class GeoPlaceSearchResponse(BaseModel):
    items: list[GeoPlaceBrief]
    total: int
    limit: int
    offset: int


class LevelCount(BaseModel):
    level: int
    label: str
    count: int


class GeoImportInfo(BaseModel):
    id: int
    filename: str
    label: Optional[str]
    imported_at: Optional[datetime]
    places_in_file: int
    created: int
    updated: int
    deactivated: int


class GeoStats(BaseModel):
    loaded: bool
    total_active: int
    inactive: int
    by_level: list[LevelCount]
    last_import: Optional[GeoImportInfo]


class GeoImportReport(BaseModel):
    filename: str
    dry_run: bool
    imported_at: Optional[datetime]
    rows_read: int
    ignored_rows: int
    skipped_rows: int
    places_in_file: int
    duplicates: int
    level_mismatches: int
    orphans: int
    by_level: list[LevelCount]
    created: Optional[int]
    updated: Optional[int]
    unchanged: Optional[int]
    deactivated: Optional[int]
    reactivated: Optional[int]
    warnings: list[str]

