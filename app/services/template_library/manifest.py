"""Manifests of library packages (strict: unknown fields are refused).

template.json ("ps-template/1")   one immutable version of a template
package.json  ("ps-shared/1")     one immutable version of an engine, vendor library or font

Both list EVERY file of the package with its sha256 and size; the package hash (see
checksums.package_hash) is the hash of the canonical manifest, so it covers every byte.
"""
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.services.template_library import constants as C
from app.services.template_library.paths import ID, SEMVER, check_relpath

Id = Annotated[str, StringConstraints(pattern=ID.pattern)]
Version = Annotated[str, StringConstraints(pattern=SEMVER.pattern)]
Hex = Annotated[str, StringConstraints(pattern=r"^#[0-9a-f]{6}$")]
Sha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,29}$")]
Text = lambda n: Annotated[str, StringConstraints(min_length=1, max_length=n)]  # noqa: E731


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Localized(Strict):
    """Descriptive text in both languages of the AI prompts (uk, en)."""
    uk: Text(600)
    en: Text(600)


class FileEntry(Strict):
    sha256: Sha
    size: int = Field(ge=0, le=C.MAX_JS_BYTES * 2)
    role: Literal["render", "media", "license", "source"] = "render"


class LicenseEntry(Strict):
    paths: list[str] = Field(min_length=1, max_length=200)      # files the licence covers
    license: Literal[C.LICENSES]  # type: ignore[valid-type]
    text: Optional[str] = None                                  # licence text file in the package
    source: Optional[Text(300)] = None                          # where it came from (page URL, npm@version)
    author: Optional[Text(200)] = None

    @field_validator("paths")
    @classmethod
    def _paths(cls, value):
        return [check_relpath(p) for p in value]


def _files(value: dict) -> dict:
    if len(value) > C.MAX_FILES:
        raise ValueError(f"забагато файлів ({len(value)}, максимум {C.MAX_FILES})")
    for rel in value:
        check_relpath(rel)
    lowered = [rel.lower() for rel in value]
    if len(set(lowered)) != len(lowered):
        raise ValueError("файли відрізняються лише регістром (на Windows це один файл)")
    return value


# ---------- template.json ----------

class Dependency(Strict):
    kind: Literal[C.SHARED_KINDS]  # type: ignore[valid-type]
    id: Id
    version: Version                                            # exact pin: reproduction


class Compat(Strict):
    library_format: Literal[1] = 1
    spec: Literal[C.SUPPORTED_SPECS]  # type: ignore[valid-type]


class SectionSlot(Strict):
    slot: Key
    type: Key                                                   # content model (hero, menu, ...)
    variant: Key
    template: str                                               # sections/<file>.html
    required: bool = False
    title: Optional[Localized] = None                           # default section title (else the type's)
    max_items: Optional[int] = Field(default=None, ge=1, le=200)
    text_limits: dict[Key, int] = Field(default_factory=dict)   # field -> max characters

    @field_validator("template")
    @classmethod
    def _template(cls, value):
        check_relpath(value)
        if not (value.startswith("sections/") and value.endswith(".html")):
            raise ValueError("шаблон секції має бути sections/<назва>.html")
        return value


class Palette(Strict):
    label: Localized
    mood: Literal["light", "dark", "colorful"]
    colors: dict[Literal["background", "surface", "text", "muted", "accent", "accent_2", "line"], Hex]
    extra: dict[Key, Hex] = Field(default_factory=dict, max_length=12)

    @field_validator("colors")
    @classmethod
    def _seven(cls, value):
        if len(value) != 7:
            raise ValueError("палітра має всі 7 кольорів: background, surface, text, muted, accent, accent_2, line")
        return value


class FontRole(Strict):
    font: Id                                                    # id of a font dependency
    weights: list[int] = Field(min_length=1, max_length=9)
    italic: bool = False

    @field_validator("weights")
    @classmethod
    def _weights(cls, value):
        if any(w < 100 or w > 900 or w % 50 for w in value):
            raise ValueError("насиченість шрифту 100–900, крок 50")
        return value


class Typography(Strict):
    heading: FontRole
    body: FontRole
    accent: Optional[FontRole] = None
    scale: dict[Key, Annotated[str, StringConstraints(pattern=r"^[0-9.]+(rem|px|em)$|^clamp\([0-9a-z.,+\- ]+\)$")]] = Field(default_factory=dict)


class Motion(Strict):
    preset: Key
    intensities: list[Literal["subtle", "normal", "expressive"]] = Field(min_length=1)
    default_intensity: Literal["subtle", "normal", "expressive"] = "normal"
    scroll_driven: bool = True                                  # CSS scroll-driven animations
    fallback: Literal["js"] = "js"                              # own JS fallback (no GSAP, no Lenis)
    files: list[str] = Field(default_factory=list)              # animations/*.css|js

    @model_validator(mode="after")
    def _default(self):
        if self.default_intensity not in self.intensities:
            raise ValueError("default_intensity має бути серед intensities")
        return self


class SceneParam(Strict):
    kind: Literal["number", "bool", "color"] = "number"
    min: Optional[float] = None
    max: Optional[float] = None
    default: float | bool | Hex
    label: Optional[Localized] = None                           # shown in the editor (else the key)

    @model_validator(mode="after")
    def _range(self):
        if self.kind == "number":
            if self.min is None or self.max is None or isinstance(self.default, (bool, str)) \
                    or not (self.min <= self.default <= self.max):
                raise ValueError("числовий параметр сцени: min <= default <= max")
        return self


class Scene(Strict):
    preset: Key
    slot: Key                                                   # the section that shows it
    params: dict[Key, SceneParam] = Field(default_factory=dict, max_length=24)
    poster: str                                                 # static fallback (no WebGL, reduced motion)
    quality: list[Literal["low", "high"]] = Field(default_factory=lambda: ["low", "high"])
    models: list[str] = Field(default_factory=list)            # models/*.glb


class TemplateManifest(Strict):
    format: Literal[C.TEMPLATE_FORMAT]  # type: ignore[valid-type]
    id: Id
    version: Version
    status: Literal["draft", "released", "deprecated"]
    title: Localized
    tagline: Localized
    description: Localized
    categories: list[Literal[C.CATEGORIES]] = Field(min_length=1)  # type: ignore[valid-type]
    tags: list[Key] = Field(default_factory=list, max_length=20)
    compat: Compat
    dependencies: list[Dependency] = Field(min_length=1)
    sections: list[SectionSlot] = Field(min_length=1, max_length=30)
    optional_sections: list[SectionSlot] = Field(default_factory=list, max_length=30)
    styles: list[str] = Field(min_length=1)
    scripts: list[str] = Field(default_factory=list)
    palettes: dict[Key, Palette] = Field(min_length=1, max_length=12)
    default_palette: Key
    typography: Typography
    motion: Motion
    scene: Optional[Scene] = None
    art: list[Key] = Field(default_factory=list)               # artistic placeholders (no photos)
    libraries: list[dict] = Field(default_factory=list)         # GSAP & co.: only after a licence review
    external: list[str] = Field(default_factory=list)           # external resources: none approved
    previews: dict[Key, str] = Field(default_factory=dict)
    licenses: list[LicenseEntry] = Field(default_factory=list)
    files: dict[str, FileEntry]

    @field_validator("files")
    @classmethod
    def _check_files(cls, value):
        return _files(value)

    @model_validator(mode="after")
    def _references(self):
        problems = []
        listed = self.files

        def need(path: str, what: str, role: Optional[str] = None):
            if path not in listed:
                problems.append(f"{what}: файла {path!r} немає в files")
            elif role and listed[path].role != role:
                problems.append(f"{what}: {path!r} має роль {listed[path].role}, потрібна {role}")

        slots = [s.slot for s in self.sections + self.optional_sections]
        if len(set(slots)) != len(slots):
            problems.append("назви слотів секцій повторюються")
        for s in self.sections + self.optional_sections:
            need(s.template, f"секція {s.slot}", "render")
        for path in self.styles:
            need(check_relpath(path), "стилі", "render")
            if not (path.startswith("styles/") and path.endswith(".css")):
                problems.append(f"стилі мають бути styles/*.css: {path!r}")
        for path in self.scripts + self.motion.files:
            need(check_relpath(path), "скрипти", "render")
        if self.default_palette not in self.palettes:
            problems.append("default_palette немає серед palettes")
        fonts = {d.id for d in self.dependencies if d.kind == "font"}
        for role in filter(None, (self.typography.heading, self.typography.body, self.typography.accent)):
            if role.font not in fonts:
                problems.append(f"шрифт {role.font!r} не оголошено в dependencies")
        kinds = [d.kind for d in self.dependencies]
        if kinds.count("engine") != 1:
            problems.append("потрібна рівно одна залежність engine")
        if len({(d.kind, d.id) for d in self.dependencies}) != len(self.dependencies):
            problems.append("одна залежність оголошена кілька разів (дві версії одного пакета)")
        if self.scene:
            need(check_relpath(self.scene.poster), "постер сцени", "render")
            for path in self.scene.models:
                need(check_relpath(path), "3D-модель", "render")
            if self.scene.slot not in slots:
                problems.append(f"сцена в слоті {self.scene.slot!r}, якого немає")
        for key, path in self.previews.items():
            need(check_relpath(path), f"прев'ю {key}", "media")
        for entry in self.licenses:
            for path in entry.paths + ([entry.text] if entry.text else []):
                need(path, "ліцензія")
        for rel, entry in listed.items():
            folder = rel.split("/")[0] if "/" in rel else ""
            expected = C.TEMPLATE_FOLDERS.get(folder)
            if expected is None:
                problems.append(f"{rel!r}: файли шаблону лише в теках {', '.join(C.TEMPLATE_FOLDERS)}")
            elif entry.role != expected:
                problems.append(f"{rel!r}: у теці {folder}/ роль має бути {expected}")
        if problems:
            raise ValueError("; ".join(problems))
        return self


# ---------- package.json (engine / vendor / font) ----------

class FontInfo(Strict):
    family: Text(80)                                            # CSS family name
    subsets: list[Literal["latin", "latin-ext", "cyrillic", "cyrillic-ext"]] = Field(min_length=1)
    coverage: Text(400)                                         # characters verified in the files' cmap
    verified_by: Text(200)                                      # tool + date of that check
    faces: list[dict] = Field(default_factory=list)            # [{file, weight, style, unicode_range}]

    @field_validator("coverage")
    @classmethod
    def _ukrainian(cls, value):
        missing = [ch for ch in C.REQUIRED_GLYPHS if ch not in value]
        if missing:
            raise ValueError(f"шрифт без символів {' '.join(missing)} — не підходить для українських сайтів")
        return value


class SharedManifest(Strict):
    format: Literal[C.SHARED_FORMAT]  # type: ignore[valid-type]
    kind: Literal[C.SHARED_KINDS]  # type: ignore[valid-type]
    id: Id
    version: Version
    status: Literal["draft", "released", "deprecated"]
    title: Text(120)
    license: Literal[C.LICENSES]  # type: ignore[valid-type]
    license_file: str                                           # licenses/<file>
    source: Text(300)                                           # e.g. npm:three@0.187.0 sha512-...
    upstream_version: Optional[Text(40)] = None                 # 0.187.0 for three
    entry: list[str] = Field(default_factory=list)              # files loaded by pages (order matters)
    global_name: Optional[Annotated[str, StringConstraints(pattern=r"^[A-Za-z_$][A-Za-z0-9_$]{0,40}$")]] = None
    requires: list[Dependency] = Field(default_factory=list)    # e.g. engine -> vendor three
    font: Optional[FontInfo] = None
    files: dict[str, FileEntry]

    @field_validator("files")
    @classmethod
    def _check_files(cls, value):
        return _files(value)

    @model_validator(mode="after")
    def _references(self):
        problems = []
        if self.license_file not in self.files or self.files[self.license_file].role != "license":
            problems.append("license_file має бути у files з роллю license")
        for path in self.entry:
            if path not in self.files:
                problems.append(f"entry {path!r} немає у files")
        if (self.kind == "font") != (self.font is not None):
            problems.append("поле font потрібне лише (і обов'язково) для kind=font")
        if self.kind == "font" and not any(p.endswith(".woff2") for p in self.files):
            problems.append("пакет шрифту без файлів .woff2")
        if self.kind == "vendor" and not self.upstream_version:
            problems.append("для vendor потрібна upstream_version (точна версія бібліотеки)")
        for rel, entry in self.files.items():
            folder = rel.split("/")[0] if "/" in rel else ""
            expected = C.SHARED_FOLDERS.get(folder)
            if expected is None or entry.role != expected:
                problems.append(f"{rel!r}: файли пакета лише в files/ (render), licenses/ (license), source/ (source)")
        if problems:
            raise ValueError("; ".join(problems))
        return self

