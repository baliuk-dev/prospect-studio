"""Demo Studio 2.0 — the template library (stage 2: foundation).

An independent package: it never imports the old Demo Studio (app.services.demo_studio)
and the old Demo Studio never imports it, so old (v1) demos keep rendering exactly as
before. The library is data in files (store/), versioned and protected by checksums:

    store/
        library.lock.json                      released package -> package hash
        templates/<template-id>/<x.y.z>/       one immutable template version
            template.json                      manifest (format "ps-template/1")
            sections/ components/ config/ styles/ scripts/ animations/ scene/
            images/ models/ previews/ licenses/
        shared/engine/<id>/<x.y.z>/            motion + scene runtime (one version per engine)
        shared/vendor/<id>/<x.y.z>/            third-party code, e.g. three 0.187.0
        shared/fonts/<id>/<x.y.z>/             web fonts with Ukrainian glyphs and ₴
            package.json                       manifest (format "ps-shared/1")

Modules
    errors      error types
    paths       safe relative paths (no traversal, no links, no odd names)
    resources   allowed file types, signatures, text checks, external-reference scan
    manifest    Pydantic models of both manifests
    validate    validation of a package on disk (manifest + every file)
    registry    discovery, versions, compatibility, lock (released = immutable)
    snapshot    exact reproduction: TemplateRef -> verified snapshot / deterministic ZIP
    serve       reading a file for a future route (all checks, headers)
    integration contracts for the editor, preview, /p/, ZIP export and publication
"""
from app.services.template_library.constants import LIBRARY_FORMAT, STORE_DIR, SUPPORTED_SPECS  # noqa: F401
