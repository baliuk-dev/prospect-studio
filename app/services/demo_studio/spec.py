"""site_spec: the validated JSON specification of a demo site (format version 1).

Everything a demo site is made of is described here, and nothing else is accepted
(extra="forbid" everywhere): metadata, a copy of the business data, the category
template, the design system with its theme (palette, fonts, spacing), component and
animation settings, responsive options and the ordered list of sections. Content is
plain text (never HTML): control and bidi-override characters are removed, lengths are
limited, links accept only http(s) / tel / mailto / viber, colours only #rrggbb, fonts
only the whitelisted stacks. The renderer can therefore trust a validated spec.

Format versions: load_spec() upgrades older specs step by step (MIGRATIONS) and refuses
newer ones, so stored demos survive future changes of the structure.
"""
import re
import unicodedata
from datetime import datetime
from typing import Annotated, Any, Literal, Optional, Union
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    create_model,
    field_validator,
    model_validator,
)

from app.services.contacts.emails import normalize_email
from app.services.contacts.phones import is_plausible_phone, normalize_phone
from app.services.demo_studio.sections import (
    ACTION_KINDS,
    ALIGNS,
    BACKGROUNDS,
    DURATIONS,
    EFFECTS,
    HOVERS,
    ICONS,
    LIMITS,
    SECTION_TYPES,
    SPACINGS,
    WIDTHS,
    FieldDef,
)

SCHEMA_VERSION = 1
DESIGN_KEYS = ("apple_glass", "premium_dark", "editorial_minimal", "modern_motion")
TEMPLATE_KEYS = ("cafe", "restaurant", "coffee_shop", "barbershop", "beauty_salon",
                 "dentistry", "medical_center", "auto_service", "hotel", "shop")
# Font stacks: system fonts only (works offline, Cyrillic everywhere). Key -> (label, CSS).
FONTS = {
    "system": ("Системний", '-apple-system, BlinkMacSystemFont, "SF Pro Text", '
               '"Segoe UI Variable Text", "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'),
    "display": ("Дисплейний гротеск", '"SF Pro Display", -apple-system, BlinkMacSystemFont, '
                '"Segoe UI Variable Display", "Segoe UI", Roboto, "Helvetica Neue", Arial, '
                'sans-serif'),
    "rounded": ("Округлий", '"SF Pro Rounded", ui-rounded, "Segoe UI Variable Display", '
                '"Segoe UI", Nunito, system-ui, sans-serif'),
    "classic_serif": ("Класична антиква", '"Cormorant Garamond", "Playfair Display", Didot, '
                      '"Bodoni MT", "Palatino Linotype", "Book Antiqua", Georgia, serif'),
    "book_serif": ("Книжкова антиква", 'Charter, "Sitka Text", Georgia, Cambria, '
                   '"Times New Roman", serif'),
    "grotesk": ("Гротеск", '"Helvetica Neue", "Arial Nova", Arial, "Segoe UI", '
                'Roboto, sans-serif'),
    "condensed": ("Вузький гротеск", 'Bahnschrift, "DIN Alternate", "Roboto Condensed", '
                  '"Arial Narrow", "Segoe UI", sans-serif'),
    "mono": ("Моноширинний", '"Cascadia Mono", "SF Mono", Consolas, "Liberation Mono", '
             '"Courier New", monospace'),
}
SOCIAL_PLATFORMS = ("instagram", "facebook", "telegram", "tiktok", "viber", "whatsapp",
                    "youtube", "linkedin", "x", "threads", "other")
URL_SCHEMES = ("http", "https")
SECTION_ID = r"^[a-z][a-z0-9-]{0,39}$"
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_EMAIL = re.compile(r"^[^@\s<>\"']{1,64}@[^@\s<>\"']{1,190}\.[a-z]{2,24}$")
# Bidi overrides / isolates and zero-width characters: never needed in visible text.
_INVISIBLE = {"\u200b", "\u200c", "\u200e", "\u200f", "\u202a", "\u202b", "\u202c", "\u202d",
              "\u202e", "\u2066", "\u2067", "\u2068", "\u2069", "\ufeff"}


class SpecError(ValueError):
    """The spec cannot be loaded: a clear message plus Pydantic's error list."""

    def __init__(self, message: str, errors: Optional[list] = None) -> None:
        super().__init__(message)
        self.errors = errors or []


def clean_text(value: Any, *, multiline: bool = False) -> Any:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return value
    text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    out = []
    for ch in text:
        if ch == "\n":
            out.append("\n" if multiline else " ")
        elif ch in _INVISIBLE or unicodedata.category(ch) in ("Cc", "Cs", "Co", "Cn"):
            continue
        else:
            out.append(ch)
    text = "".join(out)
    if multiline:
        text = re.sub(r"[ \u00a0]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
    else:
        text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def Text(max_length: int, *, multiline: bool = False, min_length: int = 0):
    return Annotated[
        str,
        BeforeValidator(lambda v: clean_text(v, multiline=multiline)),
        StringConstraints(max_length=max_length, min_length=min_length),
    ]


def safe_url(value: str, *, schemes=URL_SCHEMES) -> str:
    """An absolute URL with an allowed scheme and no characters that could break out."""
    text = clean_text(value)
    if not text:
        return ""
    if len(text) > 500:
        raise ValueError("Посилання задовге (максимум 500 символів)")
    if any(ch.isspace() for ch in text) or any(ch in text for ch in "<>\"'`\\"):
        raise ValueError("Посилання містить недопустимі символи")
    if "://" not in text and "https" in schemes:
        text = "https://" + text
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise ValueError("Некоректне посилання") from exc
    scheme = parts.scheme.lower()
    if scheme not in schemes:
        raise ValueError("Дозволені лише посилання https:// або http://")
    if scheme in ("http", "https") and ("." not in (parts.hostname or "")):
        raise ValueError("Некоректна адреса сайту")
    if parts.username or parts.password:
        raise ValueError("Посилання не може містити логін або пароль")
    return text


def _social_url(value: Any) -> str:
    return safe_url(value, schemes=("http", "https", "viber"))


def _hex(value: Any) -> str:
    text = clean_text(value)
    if not isinstance(text, str) or not _HEX.match(text):
        raise ValueError("Колір має бути у форматі #rrggbb")
    return text.lower()


def _phone(value: Any) -> str:
    text = clean_text(value)
    normalized = normalize_phone(text) if text else None
    if not normalized or not is_plausible_phone(normalized):
        raise ValueError("Некоректний номер телефону. Приклад: +380 67 123 45 67")
    return normalized


def _email(value: Any) -> str:
    text = clean_text(value)
    normalized = normalize_email(text) if text else None
    if not normalized or not _EMAIL.match(normalized):
        raise ValueError("Некоректна адреса e-mail")
    return normalized


Url = Annotated[str, BeforeValidator(lambda v: safe_url(v) if v else "")]
SocialUrl = Annotated[str, BeforeValidator(_social_url), StringConstraints(min_length=1)]
HexColor = Annotated[str, BeforeValidator(_hex)]
Phone = Annotated[str, BeforeValidator(_phone)]
Email = Annotated[str, BeforeValidator(_email)]
DesignKey = Literal[DESIGN_KEYS]  # type: ignore[valid-type]
TemplateKey = Literal[TEMPLATE_KEYS]  # type: ignore[valid-type]
FontKey = Literal[tuple(FONTS)]  # type: ignore[valid-type]


def _keys(options) -> Any:
    return Literal[tuple(key for key, _ in options)]  # type: ignore[valid-type]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", coerce_numbers_to_str=True)


# ---------- building blocks ----------

class Action(StrictModel):
    kind: _keys(ACTION_KINDS) = "none"  # type: ignore[valid-type]
    label: Text(40) = ""
    target: Text(500) = ""

    @model_validator(mode="after")
    def _target(self):
        if self.kind == "link":
            self.target = safe_url(self.target)
            if not self.target:
                raise ValueError("Для кнопки-посилання вкажи адресу https://")
        elif self.kind == "section":
            if not re.match(SECTION_ID, self.target or ""):
                raise ValueError("Для кнопки «Перейти до секції» вибери секцію")
        else:
            self.target = ""
        return self


class SectionSettings(StrictModel):
    background: _keys(BACKGROUNDS) = "default"  # type: ignore[valid-type]
    align: _keys(ALIGNS) = "start"  # type: ignore[valid-type]
    width: _keys(WIDTHS) = "normal"  # type: ignore[valid-type]
    spacing: _keys(SPACINGS) = "normal"  # type: ignore[valid-type]
    columns: Literal[2, 3, 4] = 3
    show_heading: bool = True


class SectionAnimation(StrictModel):
    effect: _keys(EFFECTS) = "fade-up"  # type: ignore[valid-type]
    stagger: bool = True
    duration: _keys(DURATIONS) = "normal"  # type: ignore[valid-type]
    delay: int = Field(default=0, ge=0, le=1000)
    hover: _keys(HOVERS) = "lift"  # type: ignore[valid-type]


def _field_type(f: FieldDef, owner: str):
    """(annotation, default) of one declared field."""
    if f.kind == "text":
        return Text(f.max_length), ""
    if f.kind == "textarea":
        return Text(f.max_length, multiline=True), ""
    if f.kind == "bool":
        return bool, True if f.default is None else bool(f.default)
    if f.kind == "select":
        return _keys(f.options), f.default or f.options[0][0]
    if f.kind == "icon":
        return Literal[ICONS], f.default or ICONS[0]  # type: ignore[valid-type]
    if f.kind == "image":
        return Optional[Annotated[int, Field(ge=1)]], None
    if f.kind == "action":
        return Action, Field(default_factory=Action)
    if f.kind == "list":
        item = create_model(f"{owner}_{f.key}_item", __base__=StrictModel,
                            **{sub.key: _field_type(sub, owner) for sub in f.item})
        return Annotated[list[item], Field(max_length=f.max_items)], Field(default_factory=list)
    raise ValueError(f"unknown field kind {f.kind}")


CONTENT_MODELS: dict[str, type[StrictModel]] = {}
SECTION_MODELS: dict[str, type[BaseModel]] = {}


class SectionBase(StrictModel):
    id: Annotated[str, StringConstraints(pattern=SECTION_ID)]
    title: Text(60, min_length=1)
    visible: bool = True
    in_nav: bool = True
    order: int = Field(default=0, ge=0, le=1000)
    variant: Text(30) = ""
    # Which role of the category recipe the section plays ("atmosphere", "rooms", ...):
    # labels and placeholders of the editor. None for a plain section.
    preset: Optional[Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,30}$")]] = None
    settings: SectionSettings = Field(default_factory=SectionSettings)
    animation: SectionAnimation = Field(default_factory=SectionAnimation)

    @model_validator(mode="after")
    def _variant(self):
        variants = SECTION_TYPES[self.type].variant_keys  # type: ignore[attr-defined]
        if not self.variant:
            self.variant = variants[0]
        elif self.variant not in variants:
            raise ValueError(f"Невідомий варіант «{self.variant}» для секції {self.type}")
        return self


for _key, _section in SECTION_TYPES.items():
    _name = "".join(part.title() for part in _key.split("_"))
    CONTENT_MODELS[_key] = create_model(
        f"{_name}Content", __base__=StrictModel,
        **{f.key: _field_type(f, _name) for f in _section.fields})
    SECTION_MODELS[_key] = create_model(
        f"{_name}Section", __base__=SectionBase,
        type=(Literal[_key], ...),
        content=(CONTENT_MODELS[_key], Field(default_factory=CONTENT_MODELS[_key])))

AnySection = Annotated[Union[tuple(SECTION_MODELS.values())], Field(discriminator="type")]


# ---------- the spec ----------

class SocialLink(StrictModel):
    platform: Literal[SOCIAL_PLATFORMS]  # type: ignore[valid-type]
    url: SocialUrl
    label: Text(60) = ""


class HoursRow(StrictModel):
    days: Text(40) = ""
    time: Text(80, min_length=1)


class Fact(StrictModel):
    """A fact taken from a data source (e.g. an OpenStreetMap tag), never invented."""
    key: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_:-]{1,40}$")]
    label: Text(120, min_length=1)
    source: Text(40) = ""


class BusinessInfo(StrictModel):
    """The demo's own copy of the business data: editing it never changes the CRM card."""
    id: Optional[int] = None
    name: Text(255, min_length=1)
    category: Text(120) = ""
    city: Text(255) = ""
    region: Text(255) = ""
    address: Text(500) = ""
    phones: Annotated[list[Phone], Field(max_length=5)] = Field(default_factory=list)
    emails: Annotated[list[Email], Field(max_length=3)] = Field(default_factory=list)
    socials: Annotated[list[SocialLink], Field(max_length=10)] = Field(default_factory=list)
    website: Url = ""
    hours: Annotated[list[HoursRow], Field(max_length=10)] = Field(default_factory=list)
    hours_source: Text(40) = ""
    facts: Annotated[list[Fact], Field(max_length=12)] = Field(default_factory=list)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lon: Optional[float] = Field(default=None, ge=-180, le=180)

    @field_validator("phones", "emails")
    @classmethod
    def _unique(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(values))


class ThemeColors(StrictModel):
    background: HexColor
    surface: HexColor
    text: HexColor
    muted: HexColor
    accent: HexColor
    accent_2: HexColor
    line: HexColor


class ThemeFonts(StrictModel):
    heading: FontKey
    body: FontKey


class Theme(StrictModel):
    palette: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,30}$")]
    colors: ThemeColors
    fonts: ThemeFonts
    spacing: Literal["compact", "regular", "airy"] = "regular"
    radius: Literal["sharp", "soft", "round"] = "soft"
    container: Literal["narrow", "regular", "wide"] = "regular"


class Components(StrictModel):
    button: Literal["pill", "rounded", "square"] = "rounded"
    card: Literal["flat", "outline", "raised", "glass"] = "outline"
    header: Literal["sticky", "static"] = "sticky"
    footer: Literal["simple", "detailed"] = "detailed"


class AnimationSettings(StrictModel):
    enabled: bool = True
    intensity: Literal["subtle", "normal", "expressive"] = "normal"
    smooth_scroll: bool = True
    hover: bool = True


class Responsive(StrictModel):
    mobile_menu: Literal["drawer", "inline"] = "drawer"
    call_bar: bool = True
    mobile_columns: Literal[1, 2] = 1
    reduce_decor: bool = True


class Meta(StrictModel):
    title: Text(120) = ""
    description: Text(300) = ""
    language: Literal["uk"] = "uk"
    generator: Text(60) = ""
    generated_at: Optional[datetime] = None
    show_demo_note: bool = True


class SiteSpec(StrictModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    meta: Meta = Field(default_factory=Meta)
    business: BusinessInfo
    category: TemplateKey
    design_system: DesignKey
    theme: Theme
    components: Components = Field(default_factory=Components)
    animation: AnimationSettings = Field(default_factory=AnimationSettings)
    responsive: Responsive = Field(default_factory=Responsive)
    sections: Annotated[list[AnySection], Field(min_length=1, max_length=LIMITS["sections"])]

    @model_validator(mode="after")
    def _sections(self):
        ids = [s.id for s in self.sections]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"Ідентифікатори секцій повторюються: {', '.join(duplicates)}")
        if sum(1 for s in self.sections if s.type == "hero") > 1:
            raise ValueError("Секція Hero може бути лише одна")
        # Order: by "order", then by position; renumbered 1..n so it is always predictable.
        ranked = sorted(enumerate(self.sections), key=lambda pair: (pair[1].order, pair[0]))
        self.sections = [section for _, section in ranked]
        for number, section in enumerate(self.sections, start=1):
            section.order = number
        return self

    def section(self, section_id: str):
        return next((s for s in self.sections if s.id == section_id), None)

    def visible_sections(self) -> list:
        return [s for s in self.sections if s.visible]


# ---------- loading and format versions ----------

# MIGRATIONS[n] turns a spec of version n into version n + 1 (dict -> dict).
MIGRATIONS: dict[int, Any] = {}


def upgrade_spec(data: dict) -> dict:
    if not isinstance(data, dict):
        raise SpecError("Специфікація має бути JSON-об'єктом")
    version = data.get("schema_version", SCHEMA_VERSION)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise SpecError("Некоректна версія формату специфікації (schema_version)")
    if version > SCHEMA_VERSION:
        raise SpecError(f"Специфікація створена новішою версією застосунку (формат {version}, "
                        f"підтримується до {SCHEMA_VERSION})")
    while version < SCHEMA_VERSION:
        data = MIGRATIONS[version](dict(data))
        version += 1
        data["schema_version"] = version
    return data


def load_spec(data: Any) -> SiteSpec:
    """Validate a spec (upgrading an older format). SpecError with readable errors."""
    if isinstance(data, SiteSpec):
        return data
    upgraded = upgrade_spec(data)
    try:
        return SiteSpec.model_validate(upgraded)
    except ValidationError as exc:
        errors = [{"loc": [str(p) for p in error["loc"]], "message": error["msg"]}
                  for error in exc.errors(include_url=False)]
        first = errors[0] if errors else {"loc": [], "message": "?"}
        where = describe_location(upgraded, first["loc"])
        raise SpecError(f"Специфікація некоректна: {where}{first['message']}", errors) from exc


def describe_location(data: dict, loc: list[str]) -> str:
    """A human path: "секція «Меню» → items → 2 → price: "."""
    if len(loc) >= 2 and loc[0] == "sections" and loc[1].isdigit():
        sections = data.get("sections") or []
        index = int(loc[1])
        title = ""
        if index < len(sections) and isinstance(sections[index], dict):
            title = str(sections[index].get("title") or sections[index].get("id") or "")
        rest = [p for p in loc[2:] if not p.endswith("Section") and p not in SECTION_TYPES]
        tail = " → ".join(rest)
        return f"секція «{title or index + 1}»" + (f" → {tail}" if tail else "") + ": "
    return (" → ".join(loc) + ": ") if loc else ""


def spec_json(spec: SiteSpec) -> dict:
    return spec.model_dump(mode="json")
