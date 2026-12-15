"""Stage 1: proof that the v1 golden tests catch changes. Each mutation is applied IN MEMORY
only (no file of the app is touched) and must make a golden test fail; the controls must pass.
Usage (from the sandbox root): python -B _tools/demo_v1_mutations.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _pytest.outcomes  # noqa: E402

from app.services.demo_studio import designs, generator, renderer  # noqa: E402
from tests import demo_v1_cases as v1  # noqa: E402
from tests import test_demo_v1_golden as t  # noqa: E402

results = []


def expect(name, fn, caught=True):
    try:
        fn()
        ok = not caught
        how = "passed"
    except (AssertionError, _pytest.outcomes.Failed) as exc:
        ok = caught
        how = (str(exc).splitlines() or ["assertion"])[0][:80]
    results.append(ok)
    print(f"{'OK  ' if ok else 'FAIL'} {'mutation' if caught else 'control '}: {name} -> {how}")


orig = renderer.asset_text
renderer.asset_text = lambda n: orig(n) + (" " if n == "core.css" else "")
expect("one space added to core.css", lambda: t.test_v1_render_unchanged("rich:apple_glass:0", "public"))
renderer.asset_text = orig

old = renderer.CONTAINER["wide"]
renderer.CONTAINER["wide"] = "1341px"
expect("wide container 1340 -> 1341 px", lambda: t.test_v1_render_unchanged("gen:full:premium_dark:restaurant", "export"))
renderer.CONTAINER["wide"] = old

variants = designs.DESIGNS["modern_motion"].variants
old = variants["hero"]
variants["hero"] = "split"
expect("Modern Motion default hero layout (generator)", lambda: t.test_generated_and_stored_specs_unchanged("gen:full:modern_motion:cafe"))
expect("Modern Motion default hero layout (page)", lambda: t.test_v1_render_unchanged("gen:full:modern_motion:cafe", "public"))
variants["hero"] = old

old = generator.DEFAULT_TITLES["faq"]
generator.DEFAULT_TITLES["faq"] = "FAQ"
expect("editor: default title of an added section", t.test_editor_transformations_unchanged)
generator.DEFAULT_TITLES["faq"] = old

orig_res = v1.resources
v1.resources = lambda: {**orig_res(), "assets/designs/new_template.css": "x"}
expect("a new file inside the v1 site/ directory", t.test_v1_resources_unchanged)
v1.resources = orig_res

expect("nothing changed: rich page", lambda: t.test_v1_render_unchanged("rich:apple_glass:0", "public"), caught=False)
expect("nothing changed: generator", lambda: t.test_generated_and_stored_specs_unchanged("gen:full:modern_motion:cafe"), caught=False)
expect("nothing changed: editor operations", t.test_editor_transformations_unchanged, caught=False)
print(f"{sum(results)}/{len(results)} as expected")
sys.exit(0 if all(results) else 1)
