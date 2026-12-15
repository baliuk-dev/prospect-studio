"""Category schemas. Tag keys and values are validated strictly: they will be used
to build source queries (Overpass) in stage 5."""
import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.text import clean_text, normalize_search

TAG_KEY_RE = re.compile(r"^[a-z][a-z0-9_:\-]{0,63}$")
TAG_VALUE_RE = re.compile(r"^(\*|[A-Za-z0-9_:;.\-]{1,100})$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{1,63}$")


class TagIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source: Literal["osm"] = "osm"
    key: str
    value: str = "*"

    @field_validator("key")
    @classmethod
    def _check_key(cls, value: str) -> str:
        if not TAG_KEY_RE.match(value):
            raise ValueError("Ключ тега: латиниця в нижньому регістрі, цифри, _ : -")
        return value

    @field_validator("value")
    @classmethod
    def _check_value(cls, value: str) -> str:
        if not TAG_VALUE_RE.match(value):
            raise ValueError("Значення тега: латиниця, цифри, _ : ; . - або *")
        return value


class TagOut(BaseModel):
    source: str
    key: str
    value: str


def _clean_tags(tags: list[TagIn]) -> list[TagIn]:
    seen: set[tuple[str, str, str]] = set()
    result: list[TagIn] = []
    for tag in tags:
        identity = (tag.source, tag.key, tag.value)
        if identity in seen:
            continue
        seen.add(identity)
        result.append(tag)
    return result


def _clean_phrases(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        phrase = clean_text(raw)
        if not 2 <= len(phrase) <= 100:
            raise ValueError("Пошукова фраза має містити від 2 до 100 символів")
        key = normalize_search(phrase)
        if key in seen:
            continue
        seen.add(key)
        result.append(phrase)
    return result


class CategoryCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name_uk: str = Field(min_length=2, max_length=120)
    slug: Optional[str] = None
    tags: list[TagIn] = Field(default_factory=list, max_length=30)
    phrases: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("slug")
    @classmethod
    def _check_slug(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        if not SLUG_RE.match(value):
            raise ValueError("Slug: латиниця в нижньому регістрі, цифри та дефіс")
        return value

    @field_validator("tags")
    @classmethod
    def _dedupe_tags(cls, value: list[TagIn]) -> list[TagIn]:
        return _clean_tags(value)

    @field_validator("phrases")
    @classmethod
    def _dedupe_phrases(cls, value: list[str]) -> list[str]:
        return _clean_phrases(value)


class CategoryUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name_uk: Optional[str] = Field(default=None, min_length=2, max_length=120)
    is_active: Optional[bool] = None
    sort_order: Optional[int] = Field(default=None, ge=0, le=100000)
    tags: Optional[list[TagIn]] = Field(default=None, max_length=30)
    phrases: Optional[list[str]] = Field(default=None, max_length=30)

    @field_validator("tags")
    @classmethod
    def _dedupe_tags(cls, value: Optional[list[TagIn]]) -> Optional[list[TagIn]]:
        return None if value is None else _clean_tags(value)

    @field_validator("phrases")
    @classmethod
    def _dedupe_phrases(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        return None if value is None else _clean_phrases(value)


class CategoryOut(BaseModel):
    id: int
    slug: str
    name_uk: str
    is_custom: bool
    is_active: bool
    sort_order: int
    tags: list[TagOut]
    phrases: list[str]

