"""Stage 10: the editor's JavaScript modules (undo/redo history, visual editing paths)
under Node's built-in test runner, and a syntax check of every frontend script.

The model test gets the real catalog and every path the renderer writes into editable
previews (4 designs x 14 section types): the browser side accepts exactly those.
Skipped when Node.js is not installed (it is not needed to run the app)."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import BASE_DIR
from tests.demo_data import ALL_DESIGNS
from tests.test_demo_stage10_export import all_sections_spec

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None,
                                reason="Node.js не встановлено: JS-тести редактора пропущено")
JS_DIR = BASE_DIR / "tests" / "js"
SCRIPTS = sorted((BASE_DIR / "frontend" / "static" / "js").glob("*.js")) + sorted(
    (BASE_DIR / "app" / "services" / "demo_studio" / "site" / "assets").glob("*.js"))
ATTRS = {"edit": "data-ps-edit", "img": "data-ps-img", "list": "data-ps-list",
         "path": "data-ps-path", "action": "data-ps-action"}


def filled(spec: dict, catalog: dict) -> dict:
    """Every text field and two items of every list filled in: the editable preview then
    shows each kind of editable element (empty ones are "Додайте…" hints)."""
    types = {t["key"]: t for t in catalog["sections"]}

    def text(desc) -> str:
        return ("Перший рядок\nДругий рядок" if desc["kind"] == "textarea"
                else "Текст")[:desc.get("max_length") or 40]

    for item in spec["sections"]:
        content = item["content"]
        for desc in types[item["type"]]["fields"]:
            if desc["kind"] in ("text", "textarea") and not content.get(desc["key"]):
                content[desc["key"]] = text(desc)
            elif desc["kind"] == "list" and not content.get(desc["key"]):
                content[desc["key"]] = [
                    {sub["key"]: text(sub) if sub["kind"] in ("text", "textarea") else
                     (None if sub["kind"] == "image" else content.get(sub["key"]))
                     for sub in desc["item"] if sub["kind"] in ("text", "textarea", "image")}
                    for _ in range(2)]
    return spec


def node_test(path: Path, env: dict | None = None) -> None:
    result = subprocess.run([NODE, "--test", "--test-reporter=tap", str(path)],
                            capture_output=True, text=True, timeout=120,
                            env={**os.environ, **(env or {})})
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
    assert re.search(r"^# fail 0$", result.stdout, re.M), result.stdout[-2000:]
    assert re.search(r"^# skipped 0$", result.stdout, re.M), result.stdout[-2000:]


def test_history_module():
    node_test(JS_DIR / "demo-history.test.js")


def test_model_module_accepts_every_rendered_path(client, tmp_path):
    catalog = client.get("/api/demo-studio/catalog").json()
    designs = []
    for design in ALL_DESIGNS:
        demo, spec = all_sections_spec(client, design)
        spec = filled(spec, catalog)
        response = client.post(f"/api/demo-studio/demos/{demo['id']}/preview",
                               json={"spec": spec, "editable": True})
        assert response.status_code == 200, response.text[:2000]
        html = response.json()["html"]
        paths = {name: sorted(set(re.findall(rf'{attr}="([^"]+)"', html)))
                 for name, attr in ATTRS.items()}
        assert paths["edit"] and paths["img"] and paths["list"], design
        designs.append({"design": design, "spec": spec, "paths": paths})
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({"types": {t["key"]: t for t in catalog["sections"]},
                                   "designs": designs}, ensure_ascii=False), encoding="utf-8")
    node_test(JS_DIR / "demo-model.test.js", {"PS_FIXTURE": str(fixture)})


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_script_syntax(script):
    result = subprocess.run([NODE, "--check", str(script)], capture_output=True, text=True,
                            timeout=60)
    assert result.returncode == 0, result.stderr
