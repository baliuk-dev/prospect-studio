"""Is the database schema new enough for a feature? (the app may run on an older base)

A positive answer is remembered per database URL: a schema never goes back while the
app runs (a restore always upgrades the restored base to the current version).
"""
from sqlalchemy import inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

# Tables of migration 0008 (stage 11.1).
STAGE_11_1 = ("lead_scores", "tags", "business_tags", "saved_views")
# Tables of migration 0009 (stage 11.2).
STAGE_11_2 = ("campaigns", "campaign_runs", "search_coverage", "import_batches")
# Tables of migration 0010 (stage 11.3; the same migration adds interactions.channel,
# direction and outcome).
STAGE_11_3 = ("message_templates", "sales_arguments")
# Tables of migration 0011 (stage 11.4).
STAGE_11_4 = ("sequences", "sequence_steps", "sequence_enrollments", "notifications")
# Tables of migration 0012 (stage 11.5).
STAGE_11_5 = ("service_catalog", "deals", "proposals", "proposal_items",
              "proposal_status_history")
# Tables of migration 0013 (stage 11.6).
STAGE_11_6 = ("demo_publications", "demo_feedback")

_ready: set[tuple[str, tuple[str, ...]]] = set()


def tables_ready(target, tables: tuple[str, ...] = STAGE_11_1) -> bool:
    """target: a Session, a Connection or an Engine."""
    if isinstance(target, Session):
        bind = target.get_bind()
        url, inspectable = str(bind.url), target.connection()
    elif isinstance(target, (Connection, Engine)):
        url, inspectable = str(target.engine.url), target
    else:
        return False
    key = (url, tables)
    if key in _ready:
        return True
    inspector = inspect(inspectable)
    if not all(inspector.has_table(name) for name in tables):
        return False
    _ready.add(key)
    return True


def forget(url: str) -> None:
    """Drop the remembered answers of one database (tests, restore)."""
    for key in [k for k in _ready if k[0] == url]:
        _ready.discard(key)
