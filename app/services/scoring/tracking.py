"""Keep scores fresh: recalculate the leads a commit changed, right after the commit.

Global Session hooks:
- after_flush collects the business ids of new / changed / deleted rows that feed the
  score (businesses, contacts, interactions, sources, website checks, activity log);
  a moved row (merge) adds its old business too;
- mark() adds ids explicitly (Core UPDATE statements that bypass the ORM);
- after_commit recalculates those leads in a new session on the same database (not after
  releasing a SAVEPOINT: the outer transaction still holds the write lock). Any
  failure is only logged: it never breaks or undoes the user's committed change (the
  background refresher retries, the card calculates on the fly);
- a rollback forgets the collected ids.
"""
import logging
from itertools import chain

from sqlalchemy import Engine, event, inspect
from sqlalchemy.orm import Session

from app.models import ActivityLog, Business, BusinessSource, Contact, Interaction
from app.models.verification import WebsiteCheck

logger = logging.getLogger(__name__)

KEY = "scoring_ids"
INTERNAL = "scoring_internal"
TRACKED = (Contact, Interaction, BusinessSource, WebsiteCheck, ActivityLog)

_installed = False


def mark(session: Session, *ids) -> None:
    if session.info.get(INTERNAL):
        return
    session.info.setdefault(KEY, set()).update(int(i) for i in ids if i)


def _collect(session: Session, flush_context) -> None:
    if session.info.get(INTERNAL):
        return
    found = set()
    for obj in chain(session.new, session.dirty, session.deleted):
        if isinstance(obj, Business):
            if obj.id:
                found.add(obj.id)
        elif isinstance(obj, TRACKED):
            if obj.business_id:
                found.add(obj.business_id)
            try:
                history = inspect(obj).attrs.business_id.history
                found.update(v for v in history.deleted if v)
            except Exception:  # noqa: BLE001 - history is an optimisation only
                pass
    if found:
        session.info.setdefault(KEY, set()).update(found)


def _after_commit(session: Session) -> None:
    if session.get_nested_transaction() is not None:
        return  # only a SAVEPOINT was released: the ids wait for the real commit
    ids = session.info.pop(KEY, None)
    if not ids or session.info.get(INTERNAL):
        return
    bind = session.bind
    if not isinstance(bind, Engine):  # a session bound to a connection: not ours to use
        return
    from app.services.scoring import service  # late import: no cycle with the models

    try:
        with Session(bind=bind, autoflush=False, expire_on_commit=False) as own:
            own.info[INTERNAL] = True
            if service.ready(own):
                service.store(own, ids)
    except Exception:  # noqa: BLE001 - never break the user's commit
        logger.exception("Lead scores were not recalculated after a change (%s leads); "
                         "the background refresh will retry", len(ids))


def _after_rollback(session: Session, previous_transaction) -> None:
    if previous_transaction.parent is None and not previous_transaction.nested:
        session.info.pop(KEY, None)


def install() -> None:
    """Register the hooks once per process (called by init_engine)."""
    global _installed
    if _installed:
        return
    event.listen(Session, "after_flush", _collect)
    event.listen(Session, "after_commit", _after_commit)
    event.listen(Session, "after_soft_rollback", _after_rollback)
    _installed = True
