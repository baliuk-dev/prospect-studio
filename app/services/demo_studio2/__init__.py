"""Demo Studio 2.0 inside the app (stage 3): the bridge between the old Demo Studio and the
template library.

The old Demo Studio (app.services.demo_studio) keeps rendering every old (v1) demo exactly
as before. In a few places it asks dispatch.is_v2(spec) — True only for site_spec format 2
— and hands such a demo to this package. This package may use the old Demo Studio's models
and helpers read-only (business data, section content models, the editor's visual-editing
layer); the template library (app.services.template_library) never imports either.

    library     the registry of the app (TEMPLATE_LIBRARY_DIR or the built-in store)
    dispatch    is_v2(...), the only thing the old code imports
    spec2       site_spec format 2 (pinned TemplateRef + content), validated against the
                pinned template version
    generate2   a new v2 demo from a template version and the business card
    render2     the renderer of v2 demos (preview / editable / public / export)
    editor2     the editor adapter (catalog, adding optional sections)
    service2    creation, parsing, preview, client link, ZIP / publication bundle
    smart       stage 7: a lead -> a personal demo in one click (template rules, data with origin)
"""
