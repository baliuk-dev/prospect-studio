"""site_spec format 2: a demo made from a template library version.

    {"schema_version": 2,
     "library": {"template", "version", "package_hash"},   pinned: exact reproduction
     "meta", "business", "responsive",                       the old models, reused
     "category", "theme": {palette, colors, extra}, "motion": {enabled, intensity},
     "scene": {enabled, quality, params},
     "sections": [{id, slot, type, variant, title, visible, in_nav, order, preset,
                   settings, animation, content}]}

Section content uses the old content models (hero, about, menu, ...), so business data,
texts and photos follow the same rules (plain text, safe links, image ids) and the editor's
forms work unchanged. Everything a template defines (slots, variants, palettes, intensities,
scene parameters and their ranges, text limits) is checked against the PINNED template
version by check_against(); a spec that does not fit its own template is refused.
"""
from datetime import datetime
from typing import Annotated, Literal, Optional, Union

from pydantic import (BaseModel, Field, StringConstraints, ValidationError, create_model, model_serializer,
                      model_validator)

from app.services.demo_studio.sections import LIMITS, SECTION_TYPES
from app.services.demo_studio.spec import (
    SECTION_ID, BusinessInfo, CONTENT_MODELS, HexColor, Meta, Responsive, SectionAnimation, SectionSettings,
    SpecError, StrictModel, Text, ThemeColors, describe_location)

SCHEMA_VERSION = 2
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,29}$")]


class LibraryRef(StrictModel):
    template: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,39}$")]
    version: Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})$")]
    package_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ThemeV2(StrictModel):
    palette: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,30}$")]   # a palette key or "custom"
    colors: ThemeColors
    extra: dict[Key, HexColor] = Field(default_factory=dict, max_length=12)


class MotionV2(StrictModel):
    enabled: bool = True
    intensity: Literal["subtle", "normal", "expressive"] = "normal"


class SceneV2(StrictModel):
    enabled: bool = True
    quality: Literal["auto", "low", "high"] = "auto"
    params: dict[Key, Union[bool, float, HexColor]] = Field(default_factory=dict, max_length=24)


class SectionV2Base(StrictModel):
    id: Annotated[str, StringConstraints(pattern=SECTION_ID)]
    slot: Key
    title: Text(60, min_length=1)
    visible: bool = True
    in_nav: bool = True
    order: int = Field(default=0, ge=0, le=1000)
    variant: Key
    preset: Optional[Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,30}$")]] = None
    settings: SectionSettings = Field(default_factory=SectionSettings)
    animation: SectionAnimation = Field(default_factory=SectionAnimation)


SECTION_MODELS = {}
for _key in SECTION_TYPES:
    _name = "".join(p.title() for p in _key.split("_"))
    SECTION_MODELS[_key] = create_model(
        f"{_name}SectionV2", __base__=SectionV2Base, type=(Literal[_key], ...),
        content=(CONTENT_MODELS[_key], Field(default_factory=CONTENT_MODELS[_key])))
AnySection = Annotated[Union[tuple(SECTION_MODELS.values())], Field(discriminator="type")]


class AutofillField(StrictModel):
    """Where one transferred value came from (stage 7): the CRM card, its category or OSM."""
    path: Text(80, min_length=1)
    source: Literal["crm", "category", "osm"]
    ref: Text(120) = ""


class AutofillChoice(StrictModel):
    template: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,39}$")]
    rule: Literal["category", "category_keywords", "name_keywords", "manual"]
    reason: Text(400, min_length=1)
    suggested: Optional[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,39}$")]] = None


class Autofill(StrictModel):
    """Stage 7: a demo made from a lead in one click. A copy taken at creation: later changes
    of the lead never reach the demo (lead_hash = sha256 of the transferred lead data)."""
    lead_id: int = Field(ge=1)
    taken_at: datetime
    lead_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    choice: AutofillChoice
    fields: Annotated[list[AutofillField], Field(max_length=80)] = Field(default_factory=list)
    missing: Annotated[list[Text(80, min_length=1)], Field(max_length=20)] = Field(default_factory=list)


class LibrarySpec(StrictModel):
    schema_version: Literal[2] = SCHEMA_VERSION
    library: LibraryRef
    autofill: Optional[Autofill] = None
    meta: Meta = Field(default_factory=Meta)
    business: BusinessInfo
    category: Key
    theme: ThemeV2
    motion: MotionV2 = Field(default_factory=MotionV2)
    scene: SceneV2 = Field(default_factory=SceneV2)
    responsive: Responsive = Field(default_factory=Responsive)
    sections: Annotated[list[AnySection], Field(min_length=1, max_length=LIMITS["sections"])]

    @model_validator(mode="after")
    def _sections(self):
        ids = [s.id for s in self.sections]
        if len(set(ids)) != len(ids):
            raise ValueError("Ідентифікатори секцій повторюються")
        slots = [s.slot for s in self.sections]
        if len(set(slots)) != len(slots):
            raise ValueError("Кожен слот шаблону може бути лише в одній секції")
        ranked = sorted(enumerate(self.sections), key=lambda pair: (pair[1].order, pair[0]))
        self.sections = [section for _, section in ranked]
        for number, section in enumerate(self.sections, start=1):
            section.order = number
        return self

    @model_serializer(mode="wrap")
    def _without_empty_autofill(self, handler):
        # Demos made before stage 7 keep exactly the JSON (and content hash) they had.
        data = handler(self)
        if data.get("autofill") is None:
            data.pop("autofill", None)
        return data

    # The old save path (service._write_spec) reads these three attributes.
    @property
    def design_system(self) -> str:
        return self.library.template

    def section(self, section_id: str):
        return next((s for s in self.sections if s.id == section_id), None)

    def visible_sections(self) -> list:
        return [s for s in self.sections if s.visible]


def load(data) -> LibrarySpec:
    """Model validation only (the template check needs the registry: check_against)."""
    if isinstance(data, LibrarySpec):
        return data
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise SpecError("Специфікація не формату 2")
    try:
        return LibrarySpec.model_validate(data)
    except ValidationError as exc:
        errors = [{"loc": [str(p) for p in e["loc"]], "message": e["msg"]} for e in exc.errors(include_url=False)]
        first = errors[0] if errors else {"loc": [], "message": "?"}
        raise SpecError(f"Специфікація некоректна: {describe_location(data, first['loc'])}{first['message']}", errors) from exc


def check_against(spec: LibrarySpec, manifest: dict) -> None:
    """The spec must fit the pinned template version (SpecError with every problem)."""
    problems = []
    slots = {s["slot"]: s for s in manifest["sections"] + manifest.get("optional_sections", [])}
    required = {s["slot"] for s in manifest["sections"] if s.get("required")}
    present = {s.slot for s in spec.sections}
    for section in spec.sections:
        slot = slots.get(section.slot)
        if slot is None:
            problems.append(f"секції «{section.title}»: слота {section.slot!r} у шаблоні немає")
            continue
        if section.type != slot["type"] or section.variant != slot["variant"]:
            problems.append(f"секція «{section.title}» має бути {slot['type']}/{slot['variant']}")
        content = section.content
        for key, limit in (slot.get("text_limits") or {}).items():
            value = getattr(content, key, "")
            if isinstance(value, str) and len(value) > limit:
                problems.append(f"«{section.title}» → {key}: не більше {limit} символів")
        if slot.get("max_items"):
            for name in ("items", "images", "members"):
                items = getattr(content, name, None)
                if isinstance(items, list) and len(items) > slot["max_items"]:
                    problems.append(f"«{section.title}»: не більше {slot['max_items']} елементів")
    for missing in sorted(required - present):
        problems.append(f"обов'язкова секція {missing!r} відсутня")
    if spec.category not in manifest["categories"]:
        problems.append(f"категорія {spec.category!r} не належить шаблону")
    if spec.theme.palette != "custom" and spec.theme.palette not in manifest["palettes"]:
        problems.append(f"палітри {spec.theme.palette!r} у шаблоні немає")
    if spec.motion.intensity not in manifest["motion"]["intensities"]:
        problems.append(f"інтенсивність {spec.motion.intensity!r} шаблон не підтримує")
    scene = manifest.get("scene")
    if scene is None:
        if spec.scene.params:
            problems.append("у шаблоні немає 3D-сцени, параметри сцени зайві")
    else:
        if spec.scene.quality != "auto" and spec.scene.quality not in scene.get("quality", ["low", "high"]):
            problems.append(f"якість сцени {spec.scene.quality!r} не підтримується")
        for key, value in spec.scene.params.items():
            param = scene["params"].get(key)
            if param is None:
                problems.append(f"параметра сцени {key!r} у шаблоні немає")
                continue
            kind = param.get("kind", "number")
            if kind == "bool" and not isinstance(value, bool):
                problems.append(f"параметр сцени {key!r} — так/ні")
            elif kind == "number" and (isinstance(value, (bool, str)) or not param["min"] <= value <= param["max"]):
                problems.append(f"параметр сцени {key!r}: від {param['min']} до {param['max']}")
            elif kind == "color" and not isinstance(value, str):
                problems.append(f"параметр сцени {key!r} — колір #rrggbb")
    if problems:
        raise SpecError("Демо не відповідає своєму шаблону: " + "; ".join(problems[:3]),
                        [{"loc": [], "message": p} for p in problems])


__all__ = ["LibrarySpec", "LibraryRef", "SECTION_MODELS", "load", "check_against", "SCHEMA_VERSION", "BaseModel"]
