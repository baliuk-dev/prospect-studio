"""Which business a demo belongs to, when businesses are merged (deduplication), and
whether the database has the Demo Studio schema.

Kept free of other services so the merge code can import it without cycles.
"""
from types import SimpleNamespace

from sqlalchemy import inspect, select, update
from sqlalchemy.orm import Session

from app.models import DemoSite

TABLES = ("demo_sites", "demo_versions", "demo_assets")
# Columns added by migration 0007 (stage 10).
COLUMNS = {"demo_versions": {"kind", "content_hash", "revision", "restored_from"},
           "demo_sites": {"public_created_at", "public_disabled_at"},
           "demo_assets": {"deleted_at"}}
_ready: set[str] = set()


def demo_tables_exist(db: Session) -> bool:
    """True when migration 0006 is applied (the app may run on an older database)."""
    inspector = inspect(db.connection())
    return all(inspector.has_table(name) for name in TABLES)


def demo_tables_ready(db: Session) -> bool:
    """True when the database has the Demo Studio schema of this version (0007).
    A positive answer is remembered per database (a schema never goes back while the
    app runs)."""
    url = str(db.get_bind().url)
    if url in _ready:
        return True
    if not demo_tables_exist(db):
        return False
    inspector = inspect(db.connection())
    for table, columns in COLUMNS.items():
        if not columns <= {c["name"] for c in inspector.get_columns(table)}:
            return False
    _ready.add(url)
    return True


def move_demos(db: Session, *, keep_id: int, drop_id: int) -> list:
    """Demo sites of the merged business move to the one that stays. Their content (the
    demo's own copy of the business data) is not touched, only the link and the id.
    Column-level queries only: works on a 0006 database too (before migration 0007)."""
    if not demo_tables_exist(db):
        return []
    rows = db.execute(select(DemoSite.id, DemoSite.title, DemoSite.site_spec)
                      .where(DemoSite.business_id == drop_id).order_by(DemoSite.id)).all()
    moved = []
    for row in rows:
        values: dict = {"business_id": keep_id}
        spec = dict(row.site_spec or {})
        if isinstance(spec.get("business"), dict):
            spec["business"] = {**spec["business"], "id": keep_id}
            values["site_spec"] = spec
        db.execute(update(DemoSite).where(DemoSite.id == row.id).values(**values))
        moved.append(SimpleNamespace(id=row.id, title=row.title))
    db.flush()
    return moved
