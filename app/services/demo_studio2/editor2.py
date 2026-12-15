"""The editor adapter for format-2 demos (template library).

The existing editor builds its forms from a catalog (GET /api/demo-studio/catalog). For a
v2 demo it receives this catalog instead (GET /api/demo-studio/demos/{id}/editor-catalog):
the same shape — so the Sections, Business, Photos, History and Client tabs work unchanged —
restricted to what the pinned template allows, plus a "library" block (template, palettes,
motion intensities, 3D-scene parameters, optional sections) for the template panel.
Design systems and category templates of the old format are not offered: a v2 demo is pinned
to its template version (another template = a new demo).
"""
import copy

from app.services.demo_studio.sections import SECTION_TYPES
from app.services.demo_studio.service import catalog as v1_catalog
from app.services.demo_studio.spec import spec_json
from app.services.demo_studio2.generate2 import section_for
from app.services.demo_studio2.spec2 import check_against, load
from app.services.template_library.snapshot import Snapshot


def catalog(snapshot: Snapshot, max_upload_mb: int = 5) -> dict:
    manifest = snapshot.manifest()
    base = copy.deepcopy(v1_catalog(max_upload_mb))
    slots = manifest["sections"] + manifest.get("optional_sections", [])
    types = []
    for slot in slots:
        if any(t["key"] == slot["type"] for t in types):
            continue
        described = SECTION_TYPES[slot["type"]].describe()
        described["variants"] = [{"key": slot["variant"], "label": slot["variant"]}]
        types.append(described)
    base["sections"] = types
    base["designs"] = []
    base["templates"] = []
    scene = manifest.get("scene")
    base["library"] = {
        "template": manifest["id"], "version": manifest["version"], "package_hash": snapshot.ref.package_hash,
        "title": manifest["title"]["uk"], "tagline": manifest["tagline"]["uk"],
        "description": manifest["description"]["uk"],
        "palettes": [{"key": k, "label": p["label"]["uk"], "mood": p["mood"], "colors": p["colors"]}
                     for k, p in manifest["palettes"].items()],
        "intensities": [{"key": k, "label": {"subtle": "Делікатно", "normal": "Звичайно",
                                             "expressive": "Виразно"}[k]} for k in manifest["motion"]["intensities"]],
        "scene": None if not scene else {"preset": scene["preset"], "params": scene["params"],
                                         "quality": ["auto"] + list(scene.get("quality", ["low", "high"]))},
        "optional_types": [s["type"] for s in manifest.get("optional_sections", [])],
        "required_slots": [s["slot"] for s in manifest["sections"] if s.get("required")],
    }
    return base


def add_section(snapshot: Snapshot, spec_data: dict, section_type: str) -> tuple[dict, str]:
    """Add the optional slot of the type (each slot once). ValueError with a readable reason."""
    manifest = snapshot.manifest()
    spec = load(spec_data)
    used = {s.slot for s in spec.sections}
    slot = next((s for s in manifest.get("optional_sections", []) if s["type"] == section_type
                 and s["slot"] not in used), None)
    if slot is None:
        raise ValueError("Шаблон не має вільного слота для секції цього типу")
    data = spec_json(spec)
    section = section_for(slot, len(data["sections"]) + 1, data["business"], "")
    ids = {s["id"] for s in data["sections"]}
    while section["id"] in ids:
        section["id"] += "-2"
    position = len(data["sections"])
    if data["sections"] and data["sections"][-1]["type"] == "contact":
        position -= 1
    data["sections"].insert(position, section)
    for number, item in enumerate(data["sections"], start=1):
        item["order"] = number
    model = load(data)
    check_against(model, manifest)
    return spec_json(model), section["id"]
