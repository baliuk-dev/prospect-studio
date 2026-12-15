"""Contracts between the template library and the rest of Demo Studio (stage 2).

Nothing here is wired into the app yet: the editor, the preview, the client link /p/{token},
the ZIP export and the publication keep using the old renderer for every existing demo.
These are the points where stage 3+ connects the library, already implemented and tested
where they do not depend on a concrete template:

  library_ref(spec)        the dispatch rule: a v1 site_spec -> None (old renderer, unchanged);
                           a v2 site_spec -> the pinned TemplateRef (library)
  plan_resources(...)      which CSS / JS / fonts / lazy (3D) files a page of a given mode
                           loads, by which URL, and which CSP sources that needs
  export_files(snapshot)   the files a ZIP / publication must contain, with flat names that
                           fit the public server rule assets/(css|js|images|fonts|models|licenses)/<name>
  LibraryRenderer,         interfaces the template renderer (stage 3) and the editor
  EditorAdapter            integration (stage 7) implement
"""
import re
from dataclasses import dataclass, field
from typing import Mapping, Optional, Protocol

from app.services.template_library.errors import LibraryError
from app.services.template_library.resources import file_type
from app.services.template_library.snapshot import Snapshot, TemplateRef

ROUTE = "/demo-studio/library"
MODES = ("preview", "editable", "public", "export")
EXPORT_FOLDERS = {".css": "css", ".js": "js", ".woff2": "fonts", ".webp": "images", ".png": "images",
                  ".jpg": "images", ".jpeg": "images", ".svg": "images", ".glb": "models"}
_FLAT = re.compile(r"[^A-Za-z0-9._-]+")


def library_ref(spec: object) -> Optional[TemplateRef]:
    """None for an old (v1) demo — it stays on the old renderer; the pinned ref for format 2."""
    if not isinstance(spec, dict) or spec.get("schema_version", 1) == 1:
        return None
    if spec.get("schema_version") != 2:
        raise LibraryError(f"невідомий формат site_spec {spec.get('schema_version')!r}")
    return TemplateRef.from_dict(spec.get("library"))


def _split(logical: str) -> tuple[str, str]:
    """("template", "styles/main.css") or ("engine/core/1.0.0", "files/motion.js")."""
    if logical.startswith("template/"):
        return "template", logical[len("template/"):]
    kind, pkg, version, rest = logical.split("/", 3)
    return f"{kind}/{pkg}/{version}", rest


def url_path(snapshot: Snapshot, logical: str) -> str:
    """URL path of a snapshot file under the library route: /demo-studio/library/<kind>/<id>/<version>/<rel>."""
    owner, rel = _split(logical)
    if owner == "template":
        owner = f"template/{snapshot.ref.id}/{snapshot.ref.version}"
    return f"{ROUTE}/{owner}/{rel}"


def export_name(logical: str) -> str:
    """Flat file name for a static site: assets/<folder>/<package>-<version>-<name>."""
    owner, rel = _split(logical)
    suffix = "." + rel.rsplit(".", 1)[-1].lower()
    folder = EXPORT_FOLDERS.get(suffix)
    if folder is None:
        raise LibraryError(f"файл {logical} не потрапляє на сайт")
    prefix = "tpl" if owner == "template" else owner.split("/", 1)[1].replace("/", "-")
    name = _FLAT.sub("-", f"{prefix}-{rel.replace('/', '-')}")[:81].lstrip("-.")
    return f"assets/{folder}/{name}"


@dataclass
class ResourcePlan:
    mode: str
    styles: list = field(default_factory=list)       # in order
    scripts: list = field(default_factory=list)      # loaded with the page, in order
    lazy: list = field(default_factory=list)         # loaded on demand (3D: vendor code)
    fonts: list = field(default_factory=list)
    csp: dict = field(default_factory=dict)          # directive -> sources to ADD to the page CSP
    degraded: bool = False                           # no trusted origin: no library files (poster, system fonts)


def _ordered(snapshot: Snapshot) -> dict:
    """Page files by group, in load order: engine/vendor entries, then template styles/scripts."""
    groups = {"styles": [], "scripts": [], "lazy": [], "fonts": []}
    for label, _ in snapshot.packages[1:]:
        raw = snapshot.manifests[label]
        prefix = f"{raw['kind']}/{raw['id']}/{raw['version']}"
        for rel in raw.get("entry", []):
            logical = f"{prefix}/{rel}"
            if rel.endswith(".css"):
                groups["styles"].append(logical)
            elif raw["kind"] == "vendor":
                groups["lazy"].append(logical)
            else:
                groups["scripts"].append(logical)
        if raw["kind"] == "font":
            groups["fonts"] += [f"{prefix}/{rel}" for rel in sorted(raw["files"]) if rel.endswith(".woff2")]
    template = snapshot.manifest()
    groups["styles"] += [f"template/{p}" for p in template["styles"]]
    motion = template.get("motion", {}).get("files", [])
    groups["styles"] += [f"template/{p}" for p in motion if p.endswith(".css")]
    groups["scripts"] += [f"template/{p}" for p in motion if p.endswith(".js")]
    groups["scripts"] += [f"template/{p}" for p in template.get("scripts", [])]
    return groups


def plan_resources(snapshot: Snapshot, mode: str, *, origin: Optional[str]) -> ResourcePlan:
    """What a page of `mode` loads from the library. Pages of the app (preview, editable, public
    /p/) run with an opaque origin, so files are addressed by absolute URL of the trusted app
    origin and allowed by CSP path sources; without a trusted origin nothing is loaded.
    Static sites (export: ZIP and publication) use relative assets/... paths."""
    if mode not in MODES:
        raise LibraryError(f"невідомий режим {mode!r}")
    plan = ResourcePlan(mode=mode)
    groups = _ordered(snapshot)
    if mode == "export":
        for name, items in groups.items():
            setattr(plan, name, [export_name(p) for p in items])
        return plan
    if not origin:
        plan.degraded = True
        return plan
    for name, items in groups.items():
        setattr(plan, name, [origin + url_path(snapshot, p) for p in items])
    base = f"{origin}{ROUTE}/"
    plan.csp = {"script-src": [base] if plan.scripts or plan.lazy else [], "style-src": [base] if plan.styles else [],
                "font-src": [base] if plan.fonts else [], "img-src": [base]}
    return plan


@dataclass(frozen=True)
class ExportFile:
    path: str
    data: bytes
    mime: str


def export_files(snapshot: Snapshot) -> list[ExportFile]:
    """Every library file a static site needs (+ licence texts), deterministic order, unique names."""
    out, seen = [], {}
    scene = bool(snapshot.manifest().get("scene"))
    for logical in sorted(snapshot.files):
        owner, rel = _split(logical)
        if rel.startswith(("sections/", "config/", "source/")) or rel.endswith((".html", ".json")):
            continue                                     # templates and configs are used by the renderer
        if not scene and owner.startswith("vendor/"):
            continue                                     # vendor code is loaded only by a 3D scene
        if rel.startswith("licenses/"):
            prefix = "tpl" if owner == "template" else owner.split("/", 1)[1].replace("/", "-")
            path = f"assets/licenses/{_FLAT.sub('-', prefix + '-' + rel.split('/', 1)[1])}"
        else:
            path = export_name(logical)
        if path in seen:
            raise LibraryError(f"однакова назва в експорті: {seen[path]} і {logical}")
        seen[path] = logical
        out.append(ExportFile(path=path, data=snapshot.files[logical], mime=file_type(rel).mime))
    return out


@dataclass
class RenderOutput:
    html: str
    csp: str
    css: str = ""
    js: str = ""
    sections: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    files: list = field(default_factory=list)        # ExportFile list (export mode)


class LibraryRenderer(Protocol):
    """Renders a v2 site_spec with the pinned snapshot (stage 3). Same modes and guarantees as
    the old renderer: text is escaped, inline code is allowed only by CSP hashes, no network."""

    def render(self, snapshot: Snapshot, spec: dict, mode: str, *, assets: Mapping[int, object],
               origin: Optional[str]) -> RenderOutput: ...


class EditorAdapter(Protocol):
    """What the editor needs for a v2 demo (stage 7): forms, allowed values, defaults."""

    def catalog(self, snapshot: Snapshot) -> dict: ...

    def new_spec(self, snapshot: Snapshot, business: dict, *, palette: Optional[str] = None) -> dict: ...

    def validate(self, snapshot: Snapshot, spec: dict) -> dict: ...
