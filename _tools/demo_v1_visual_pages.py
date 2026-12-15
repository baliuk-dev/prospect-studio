"""Stage 1 visual snapshots: v1 demos rendered by the unchanged v1 renderer as standalone
pages (public mode, images as small generated data: PNGs, fixed date). Written to
_tools/.tmp-demo-v1/visual/<name>.html for _tools/demo_v1_browser.mjs.
Usage: python -B _tools/demo_v1_visual_pages.py
"""
import base64
import json
import struct
import sys
import zlib
from pathlib import Path

SANDBOX = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SANDBOX))

from app.services.demo_studio.renderer import AssetRef, render_site  # noqa: E402
from app.services.demo_studio.spec import load_spec  # noqa: E402
from tests import demo_v1_cases as v1  # noqa: E402

OUT = SANDBOX / "_tools" / ".tmp-demo-v1" / "visual"
COLORS = [(196, 120, 64), (64, 120, 196), (90, 160, 110), (180, 70, 110), (220, 190, 80),
          (120, 90, 180), (60, 60, 60), (230, 230, 230)]


def png(rgb, w=120, h=80) -> str:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))  # noqa: E731
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(data).decode()


ASSETS = {i: AssetRef(url=png(COLORS[i - 1]), width=1200, height=800) for i in v1.ASSET_IDS}
PAGES = {f"{d}-rich0": f"rich:{d}:0" for d in v1.DESIGNS} | {f"{d}-rich1": f"rich:{d}:1" for d in v1.DESIGNS} \
    | {f"{d}-cafe": f"gen:full:{d}:cafe" for d in v1.DESIGNS}

OUT.mkdir(parents=True, exist_ok=True)
cases = v1.cases()
for name, case_id in PAGES.items():
    html = render_site(load_spec(cases[case_id]), mode="public", assets=ASSETS, img_src="data:", now=v1.NOW).html
    (OUT / f"{name}.html").write_bytes(html.encode("utf-8"))
(OUT / "pages.json").write_text(json.dumps(PAGES, indent=1), encoding="utf-8")
print(f"{len(PAGES)} pages -> {OUT}")
