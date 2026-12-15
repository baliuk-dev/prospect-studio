"""The public demo server (stage 11.6): a separate, minimal process for published demos.

Run it with `python -m app.public_server` (run_public.bat on Windows). It serves only what
the main app exported into PUBLIC_SITE_DIR/sites/{token}/ (static files listed in each
site's manifest) and accepts one kind of input: a short feedback form, stored in its own
small SQLite file PUBLIC_SITE_DIR/feedback.db. The main app imports that file and shows
the feedback for review.

Isolation by construction: this package uses only the standard library, Starlette and
uvicorn. It never imports app.core, app.database, app.models, app.services or SQLAlchemy,
never reads the CRM database and has no API of the main app (tests check the imports in a
fresh interpreter). If somebody breaks into this process, the CRM is not reachable through
it: the only data it holds are the published pages and the not yet imported feedback.
"""
