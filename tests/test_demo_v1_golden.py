"""Demo Studio 2.0, stage 1: the OLD (v1) Demo Studio must stay exactly as it is.

Compares the v1 renderer, generator, editor data and resources with the golden files in
tests/golden/demo_v1/ (built by tests/demo_v1_cases.py). No database, no network.
A failure means a v1 demo would look or behave differently: fix the change, or — only if
the change to old demos is intended and approved — regenerate the golden files with
    python -m tests.demo_v1_cases --write
"""
import difflib
import json

import pytest

from app.services.demo_studio import renderer
from app.services.demo_studio.spec import SpecError, SiteSpec, load_spec, spec_json
from tests import demo_v1_cases as v1

MANIFEST = json.loads((v1.GOLDEN / "manifest.json").read_text(encoding="utf-8"))
CASES = v1.cases()
PAIRS = [(cid, mode) for cid, _, mode in v1.case_mode_pairs(CASES)]


def first_difference(old: str, new: str, context: int = 3) -> str:
    diff = difflib.unified_diff(old.splitlines(), new.splitlines(), "golden", "now", n=context, lineterm="")
    return "\n".join(list(diff)[:40])


def test_case_list_is_complete():
    """Every design x every category template x both data sets, every palette, rich demos."""
    assert set(CASES) == set(MANIFEST["specs"])
    assert len([c for c in CASES if c.startswith("gen:")]) == 2 * len(v1.DESIGNS) * len(v1.TEMPLATES)
    assert {c.split(":")[1] for c in CASES if c.startswith("rich:")} == set(v1.DESIGNS)
    assert len(PAIRS) == len(MANIFEST["renders"])


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_generated_and_stored_specs_unchanged(case_id):
    assert v1.sha(v1.canonical(v1.build_case(case_id))) == MANIFEST["specs"][case_id], \
        f"{case_id}: the v1 generator (or spec normalisation) produces a different site_spec"


@pytest.mark.parametrize("case_id,mode", PAIRS, ids=[f"{c}#{m}" for c, m in PAIRS])
def test_v1_render_unchanged(case_id, mode):
    golden = MANIFEST["renders"][f"{case_id}#{mode}"]
    spec = v1.build_case(case_id)          # built now: a generator change shows up here too
    now = v1.summary(v1.render(spec, mode))
    # Readable failures first: structure, then connected CSS / JS, then the bytes.
    assert now["sections"] == golden["sections"], "section structure (ids, types, variants, classes) changed"
    assert now["skipped"] == golden["skipped"], "other sections are skipped as empty"
    assert now["inline"] == golden["inline"], "inline <style> / <script> blocks changed"
    assert now["external"] == golden["external"], "linked files / external links changed"
    assert (now["css"], now["js"], now["csp"]) == (golden["css"], golden["js"], golden["csp"]), \
        "page CSS, JS or Content-Security-Policy changed"
    if now["html"] != golden["html"]:
        stored = v1.html_file(case_id, mode)
        detail = first_difference(stored.read_text(encoding="utf-8"), v1.render(spec, mode).html) \
            if stored.exists() else "(full HTML stored only for rich demos; compare with git / backup)"
        pytest.fail(f"HTML of {case_id} in mode {mode} changed:\n{detail}")


@pytest.mark.parametrize("case_id,mode", [(c, m) for c in CASES if c.startswith("rich:") for m in v1.FULL_HTML_MODES])
def test_stored_full_html_matches_manifest(case_id, mode):
    stored = v1.html_file(case_id, mode).read_text(encoding="utf-8")
    assert v1.sha(stored) == MANIFEST["renders"][f"{case_id}#{mode}"]["html"]


def test_v1_resources_unchanged():
    """Every template, stylesheet and script the v1 renderer reads — no edits, no new or
    removed files in site/ (the new template library must live elsewhere)."""
    now, golden = v1.resources(), MANIFEST["resources"]
    changed = sorted(k for k in now.keys() & golden.keys() if now[k] != golden[k])
    assert not changed, f"v1 resources changed: {changed}"
    assert now.keys() == golden.keys(), f"added: {sorted(now.keys() - golden.keys())}, removed: {sorted(golden.keys() - now.keys())}"


def test_v1_surface_unchanged():
    """Keys, variants, fields, options, designs and templates that stored demos rely on."""
    now = v1.surface()
    if v1.sha(v1.canonical(now)) != MANIFEST["surface"]:
        golden = json.loads((v1.GOLDEN / "surface.json").read_text(encoding="utf-8"))
        changed = sorted(k for k in golden.keys() | now.keys() if v1.canonical(golden.get(k)) != v1.canonical(now.get(k)))
        pytest.fail(f"v1 surface changed in: {changed}")


def test_editor_catalog_unchanged():
    """Everything the old editor builds its forms from (GET /api/demo-studio/catalog)."""
    now = v1.catalog()
    if v1.sha(v1.canonical(now)) != MANIFEST["catalog"]:
        golden = json.loads((v1.GOLDEN / "catalog.json").read_text(encoding="utf-8"))
        changed = sorted(k for k in golden.keys() | now.keys() if v1.canonical(golden.get(k)) != v1.canonical(now.get(k)))
        pytest.fail(f"editor catalog changed in: {changed}")


def test_editor_transformations_unchanged():
    """Adding every section type and switching between all designs (server side of the editor)."""
    now, golden = v1.transforms(), MANIFEST["transforms"]
    assert sorted(k for k in golden if now.get(k) != golden[k]) == []


def test_zip_layout_and_readme_unchanged():
    from app.services.demo_studio.export import site_images
    for cid, names in MANIFEST["export_images"].items():
        assert [f"{i}={n}" for i, n in site_images(load_spec(CASES[cid]))] == names, cid
        assert v1.sha(v1.readme_text(CASES[cid])) == MANIFEST["readme"][cid], cid
    for path in v1.GOLDEN.glob("html/*.readme.md"):
        cid = path.name.split(".")[0].replace("__", ":")
        assert path.read_text(encoding="utf-8") == v1.readme_text(CASES[cid])


@pytest.mark.parametrize("path", sorted((v1.GOLDEN / "specs").glob("*.json")), ids=lambda p: p.stem)
def test_stored_v1_specs_reopen_identically(path):
    """An old demo as stored in demo_sites.site_spec loads and saves back byte-identical."""
    stored = json.loads(path.read_text(encoding="utf-8"))
    loaded = load_spec(stored)
    assert isinstance(loaded, SiteSpec) and loaded.schema_version == 1
    assert v1.canonical(spec_json(loaded)) == v1.canonical(stored)


def test_generation_is_deterministic():
    """Building a case twice gives the same spec (nothing random or time-dependent leaks in)."""
    assert all(v1.canonical(v1.build_case(c)) == v1.canonical(CASES[c]) for c in CASES)


# ---------- the future template library must be able to live next to v1 ----------

def test_v1_renderer_reads_only_its_own_directory():
    env = renderer.environment()
    assert [str(p) for p in env.loader.searchpath] == [str(renderer.TEMPLATES_DIR)]
    assert renderer.TEMPLATES_DIR.parent == renderer.ASSETS_DIR.parent == renderer.SITE_DIR
    with pytest.raises(ValueError):
        renderer.asset_text("../renderer.py")


def test_v1_spec_refuses_fields_of_another_format():
    """A v2 field can never slip into a v1 demo: v1 specs stay strict (extra="forbid")."""
    spec = dict(CASES["rich:apple_glass:0"])
    for extra in ({"library": {"template": "x", "version": 1}}, {"motion": {}}, {"scene": {}}):
        with pytest.raises(SpecError):
            load_spec({**spec, **extra})


def test_newer_format_is_never_handled_as_v1():
    """Whatever format 2 becomes, the v1 model and renderer must not take it."""
    spec = {**CASES["rich:apple_glass:0"], "schema_version": 2}
    try:
        loaded = load_spec(spec)
    except SpecError:
        return
    assert not isinstance(loaded, SiteSpec)
