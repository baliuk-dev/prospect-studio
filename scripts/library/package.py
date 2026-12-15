"""Assemble the library packages (templates of src/templates + their shared packages) into a store and lock them.

    node scripts/library/build.mjs                     (bundle + font check -> scripts/library/dist)
    python -B scripts/library/package.py [--root DIR]  (default: the real store of the app)

Writes, each as a released package with every file hashed:
    shared/vendor/three/0.187.0      build 1 of the scenes: Three.js 0.187.0 + projector (one IIFE, global PSScenes)
    shared/vendor/three/0.187.1      build 2: the same Three.js 0.187.0 + projector + glass (package version 0.187.1,
                                     upstream_version 0.187.0: the library's own rebuild, not a newer Three.js)
    shared/engine/core/1.0.0         engine.css, motion.js, scene-loader.js -> vendor three 0.187.0
    shared/engine/core/1.1.0         the same three files, byte for byte -> vendor three 0.187.1
    shared/fonts/<id>/<version>      every font of dist/fonts.json, latin / cyrillic / cyrillic-ext
    templates/<id>/<version>         every template of src/templates
then records them in library.lock.json (release). A package already in the lock is never
rewritten: identical content is skipped, different content is refused (new version instead).
"""
import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.services.template_library import constants as C  # noqa: E402
from app.services.template_library.__main__ import release  # noqa: E402
from app.services.template_library.checksums import render_hash, sha256  # noqa: E402
from app.services.template_library.registry import Registry, read_lock  # noqa: E402

HERE = Path(__file__).resolve().parent
DIST, NM, SRC = HERE / "dist", HERE / "node_modules", HERE / "src"
ROLES = {**C.TEMPLATE_FOLDERS, **C.SHARED_FOLDERS}


def integrity(name: str) -> str:
    lock = json.loads((HERE / "package-lock.json").read_text(encoding="utf-8"))
    entry = lock["packages"][f"node_modules/{name}"]
    return f"npm:{name}@{entry['version']} {entry['integrity']}"


def write(folder: Path, manifest: dict, files: dict[str, bytes], manifest_name: str) -> dict:
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    entries = {}
    for rel in sorted(files):
        path = folder / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(files[rel])
        entries[rel] = {"sha256": sha256(files[rel]), "size": len(files[rel]), "role": ROLES[rel.split("/")[0]]}
    raw = {**manifest, "files": entries}
    (folder / manifest_name).write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return raw


def shared(kind, pid, version, title, license_, license_file, source, files, **extra):
    manifest = {"format": C.SHARED_FORMAT, "kind": kind, "id": pid, "version": version, "status": "released",
                "title": title, "license": license_, "license_file": license_file, "source": source, **extra}
    return (Path("shared") / C.SHARED_DIRS[kind] / pid / version, manifest, files, C.SHARED_MANIFEST)


def packages() -> list:
    build = json.loads((DIST / "build.json").read_text(encoding="utf-8"))
    fonts = json.loads((DIST / "fonts.json").read_text(encoding="utf-8"))
    out = []
    # (package version, build key, dist file, title, scenes entry): build 1 is locked, its bytes never change
    for version, key, dist_file, title, source in (
            ("0.187.0", "bundle", "ps-scenes.js", "Three.js 0.187.0 + сцени PROSPECT STUDIO", "scripts/library/scenes"),
            ("0.187.1", "bundle2", "ps-scenes-2.js", "Three.js 0.187.0 + сцени PROSPECT STUDIO (збірка 2: projector, glass)",
             "scripts/library/scenes, entry index2.js")):
        info = build[key]
        if any(info["scan"].values()) or info["urls"] != ["http://www.w3.org/1999/xhtml"] or not info["reproducible"]:
            raise SystemExit(f"bundle check failed: {info}")
        bundle = (DIST / dist_file).read_bytes()
        if sha256(bundle) != info["sha256"]:
            raise SystemExit(f"dist/{dist_file} differs from dist/build.json: run node build.mjs")
        notice = (f"PSScenes bundle: Three.js {build['three']} (MIT, licenses/three.txt) and the scene presets of\n"
                  f"PROSPECT STUDIO ({source}), built with esbuild {build['esbuild']} (minified IIFE, legal comments kept).\n"
                  f"sha256 {info['sha256']}\n")
        if version != "0.187.0":
            notice += ("Package version 0.187.1 is the library's own second build of the scenes; the Three.js inside is\n"
                       "the same upstream 0.187.0 (upstream_version), unchanged. The glass preset uses the simplex noise\n"
                       "of Ashima Arts / Stefan Gustavson (MIT) in its shader.\n")
        out.append(shared("vendor", "three", version, title, "MIT", "licenses/three.txt",
                          integrity("three") + " · esbuild " + build["esbuild"],
                          {"files/ps-scenes.js": bundle, "licenses/three.txt": (NM / "three" / "LICENSE").read_bytes(),
                           "licenses/NOTICE.txt": notice.encode()},
                          upstream_version="0.187.0", entry=["files/ps-scenes.js"], global_name="PSScenes"))
    engine = SRC / "engine"
    for version, vendor in (("1.0.0", "0.187.0"), ("1.1.0", "0.187.1")):      # 1.1.0: the same files, the scenes of build 2
        out.append(shared("engine", "core", version, "Рушій анімацій і 3D PROSPECT STUDIO", "own", "licenses/LICENSE.txt",
                          "PROSPECT STUDIO (scripts/library/src/engine)",
                          {"files/engine.css": (engine / "engine.css").read_bytes(), "files/motion.js": (engine / "motion.js").read_bytes(),
                           "files/scene-loader.js": (engine / "scene-loader.js").read_bytes(),
                           "licenses/LICENSE.txt": "Рушій анімацій PROSPECT STUDIO: власний код, лише для сайтів, створених у PROSPECT STUDIO.\n".encode()},
                          entry=["files/engine.css", "files/motion.js", "files/scene-loader.js"],
                          requires=[{"kind": "vendor", "id": "three", "version": vendor}]))
    for fid, info in fonts.items():
        files = {f"files/{f['file']}": (NM / info["package"] / "files" / f["file"]).read_bytes() for f in info["files"]}
        for f in info["files"]:
            if sha256(files[f"files/{f['file']}"]) != f["sha256"]:
                raise SystemExit(f"{f['file']} differs from dist/fonts.json: run node build.mjs")
        files["licenses/OFL.txt"] = (NM / info["package"] / "LICENSE").read_bytes()
        out.append(shared("font", fid, info["version"], f"{info['css_family']} {info['version']}", "OFL-1.1", "licenses/OFL.txt",
                          integrity(info["package"]), files,
                          font={"family": info["css_family"], "subsets": info["subsets"], "coverage": info["coverage"],
                                "verified_by": f"scripts/library/build.mjs (cmap WOFF2), {info.get('verified_at') or build['built_at'][:10]}",
                                "faces": [{"file": f"files/{f['file']}", "weight": f["weight"], "style": f["style"],
                                           "unicode_range": f["unicode_range"]} for f in info["files"]]}))
    for tdir in sorted(p for p in (SRC / "templates").iterdir() if p.is_dir()):
        manifest = json.loads((tdir / "template.json").read_text(encoding="utf-8"))
        files = {p.relative_to(tdir).as_posix(): p.read_bytes() for p in sorted(tdir.rglob("*"))
                 if p.is_file() and p.name != "template.json"}
        files["licenses/NOTICE.txt"] = NOTICES.get(f"{manifest['id']}@{manifest['version']}", NOTICES.get(manifest["id"], "")).encode()
        out.append((Path("templates") / manifest["id"] / manifest["version"], manifest, files, C.TEMPLATE_MANIFEST))
    return out


NOTICES = {
    "noir-cinema@1.0.2": ("noir-cinema 1.0.2 — шаблон PROSPECT STUDIO (1.0.1 + суцільна шапка й прокручування в body на телефонах і планшетах).\n"
                          "Розмітка, стилі, скрипти й анімації — власна робота PROSPECT STUDIO.\n"
                          "images/projector-poster.webp — процедурна графіка (scripts/library/make_art.py, seed 1895):\n"
                          "жодних фотографій чи сторонніх зображень.\n"
                          "Шрифти Cormorant і Commissioner (SIL OFL 1.1) та Three.js (MIT) — окремі пакети бібліотеки\n"
                          "з власними ліцензіями.\n"),
    "noir-cinema@1.0.1": ("noir-cinema 1.0.1 — шаблон PROSPECT STUDIO (1.0.0 + непрозора шапка на телефоні після прокручування).\n"
                          "Розмітка, стилі, скрипти й анімації — власна робота PROSPECT STUDIO.\n"
                          "images/projector-poster.webp — процедурна графіка (scripts/library/make_art.py, seed 1895):\n"
                          "жодних фотографій чи сторонніх зображень.\n"
                          "Шрифти Cormorant і Commissioner (SIL OFL 1.1) та Three.js (MIT) — окремі пакети бібліотеки\n"
                          "з власними ліцензіями.\n"),
    "noir-cinema": ("noir-cinema 1.0.0 — шаблон PROSPECT STUDIO.\n"
                    "Розмітка, стилі, скрипти й анімації — власна робота PROSPECT STUDIO.\n"
                    "images/projector-poster.webp — процедурна графіка (scripts/library/make_art.py, seed 1895):\n"
                    "жодних фотографій чи сторонніх зображень.\n"
                    "Шрифти Cormorant і Commissioner (SIL OFL 1.1) та Three.js (MIT) — окремі пакети бібліотеки\n"
                    "з власними ліцензіями.\n"),
    "clinic-pure": ("clinic-pure 1.0.0 — шаблон PROSPECT STUDIO.\n"
                    "Розмітка, стилі, скрипти й анімації — власна робота PROSPECT STUDIO.\n"
                    "Декоративна графіка шаблону — лише CSS (градієнти, лінії): жодних фотографій,\n"
                    "сторонніх зображень чи 3D. Фото на сайті — тільки ті, що завантажені для конкретного демо.\n"
                    "Шрифти Onest і Golos Text (SIL OFL 1.1) — окремі пакети бібліотеки з власними ліцензіями.\n"),
    "beauty-spa": ("beauty-spa 1.0.0 — шаблон PROSPECT STUDIO (салон краси, SPA, косметологія).\n"
                   "Розмітка, стилі, скрипти й анімації — власна робота PROSPECT STUDIO.\n"
                   "images/stones.webp — процедурна графіка (scripts/library/make_art.py beauty, seed 1928):\n"
                   "натюрморт зі SPA-каменів і гілки евкаліпта, жодних фотографій чи сторонніх зображень.\n"
                   "Галька, листок, печатка, топографічна мапа й зерно паперу — CSS / вбудований SVG.\n"
                   "Фото на сайті — тільки ті, що завантажені для конкретного демо.\n"
                   "Шрифти Noto Serif Display і Montserrat (SIL OFL 1.1) — окремі пакети бібліотеки\n"
                   "з власними ліцензіями.\n"),
    # a released version keeps its sources frozen in src/templates/<id>-<version> and its NOTICE here
    "aurora-glass@1.0.0": ("aurora-glass 1.0.0 — шаблон PROSPECT STUDIO.\n"
                     "Розмітка, стилі, скрипти й анімації — власна робота PROSPECT STUDIO.\n"
                     "images/glass-poster.webp — процедурна графіка (scripts/library/make_art.py aurora, seed 2026):\n"
                     "жодних фотографій чи сторонніх зображень. Аура, зерно, орбіти й капсули — CSS.\n"
                     "3D-сцена glass (скло з переломленням) — процедурна: геометрія й шейдери PROSPECT STUDIO\n"
                     "у пакеті vendor three 0.187.1 (шум у шейдері — simplex noise Ashima Arts / Stefan Gustavson, MIT).\n"
                     "Шрифти Unbounded і Manrope (SIL OFL 1.1) та Three.js (MIT) — окремі пакети бібліотеки\n"
                     "з власними ліцензіями.\n"),
    "aurora-glass@1.1.0": ("aurora-glass 1.1.0 — шаблон PROSPECT STUDIO (технологічний бренд, студія).\n"
                           "Розмітка, стилі, скрипти й анімації — власна робота PROSPECT STUDIO.\n"
                           "images/glass-poster.webp — процедурна графіка (scripts/library/make_art.py aurora, seed 2026),\n"
                           "та сама, що в 1.0.0: жодних фотографій чи сторонніх зображень. Аура, зерно, орбіти, промені — CSS.\n"
                           "3D-сцена glass (скло з переломленням) — процедурна: геометрія й шейдери PROSPECT STUDIO\n"
                           "у пакеті vendor three 0.187.1 (шум у шейдері — simplex noise Ashima Arts / Stefan Gustavson, MIT).\n"
                           "Шрифти Unbounded і Manrope (SIL OFL 1.1) та Three.js (MIT) — окремі пакети бібліотеки\n"
                           "з власними ліцензіями.\n"),
}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=C.STORE_DIR)
    root = parser.parse_args(argv).root.resolve()
    locked = read_lock(root)["packages"] if (root / C.LOCK_FILE).exists() else {}
    for rel, manifest, files, name in packages():
        label = f"{manifest.get('kind', 'template')}:{manifest['id']}@{manifest['version']}"
        if label in locked:
            with tempfile.TemporaryDirectory() as tmp:
                raw = write(Path(tmp) / "p", manifest, files, name)
                same = (root / rel / name).exists() and render_hash(raw) == locked[label]["render"]
            print(("unchanged " if same else "REFUSED (locked, different content) ") + label)
            if not same:
                return 1
            continue
        write(root / rel, manifest, files, name)
        print("written", label, len(files), "files")
    print("locked:", release(Registry(root)) or "nothing new")
    registry = Registry(root)
    bad = {e.key.label: e.problems + e.report.errors for e in registry.entries.values() if not e.usable}
    if registry.problems or bad:
        print(json.dumps({"store": registry.problems, "packages": bad}, ensure_ascii=False, indent=1))
        return 1
    print("store ok:", len(registry.entries), "packages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
