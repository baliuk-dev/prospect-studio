"""Lead scores in the database: calculate, store, read, find stale ones.

Only lead_scores rows are written here. The lead's data (statuses, priority, contacts,
website status...) is only read.

A score row is stale when it is missing, was made with other rules (rules_version) or
is older than the lead's updated_at (every CRM change touches it). The session hooks in
tracking.py recalculate the leads changed by a commit right after it; the background
refresher (refresher.py) catches everything else (new rules, the first run after the
upgrade, changes made while the app was stopped).
"""
import logging
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.database.readiness import tables_ready
from app.models import (
    Business,
    BusinessSource,
    Category,
    Contact,
    Interaction,
    LeadScore,
)
from app.models.business import ContactVerification
from app.models.mixins import utcnow
from app.models.scoring import ScoreTier
from app.schemas.scoring import FactorOut, ScoreOut, ScoringRules, ScoringStatus
from app.services.crm.common import live_conditions
from app.services.demo_studio.osm import merged_tags
from app.services.scoring.engine import LeadInputs, ScoreResult, evaluate
from app.services.scoring.rules import load_rules
from app.workers.timeutil import as_utc

logger = logging.getLogger(__name__)

BATCH = 500
UPGRADE_HINT = ("База даних не оновлена до версії 1.1.0 (немає таблиць оцінки лідів, міток і "
                "збережених виглядів). Виконай: .\\.venv\\Scripts\\python.exe -m alembic "
                "upgrade head")


class SchemaOutdatedError(AppError):
    status_code = 503
    code = "schema_outdated"


def ready(db: Session) -> bool:
    return tables_ready(db)


def ensure_ready(db: Session) -> None:
    if not ready(db):
        raise SchemaOutdatedError(UPGRADE_HINT)


# ---------- inputs ----------

def load_inputs(db: Session, ids: Iterable[int]) -> tuple[dict[int, LeadInputs], dict]:
    """Inputs of the live leads among ids, and {id: updated_at} of those leads."""
    ids = list(ids)
    rows = db.execute(
        select(Business.id, Business.crm_status, Business.website_status, Business.website_url,
               Business.category_id, Business.updated_at)
        .where(Business.id.in_(ids), *live_conditions())
    ).all()
    inputs = {
        r.id: LeadInputs(business_id=r.id, crm_status=r.crm_status, website_status=r.website_status,
                         website_url=r.website_url, category_id=r.category_id)
        for r in rows
    }
    updated = {r.id: r.updated_at for r in rows}
    if not inputs:
        return inputs, updated
    live = list(inputs)
    category_ids = {i.category_id for i in inputs.values() if i.category_id}
    if category_ids:
        names = dict(db.execute(select(Category.id, Category.name_uk)
                                .where(Category.id.in_(category_ids))).all())
        for item in inputs.values():
            item.category_name = names.get(item.category_id)
    for business_id, kind, verification in db.execute(
            select(Contact.business_id, Contact.type, Contact.verification_status)
            .where(Contact.business_id.in_(live), Contact.deleted_at.is_(None))):
        item = inputs[business_id]
        item.contact_types.add(kind)
        if verification == ContactVerification.VERIFIED:
            item.verified_contact = True
    for business_id, kind in db.execute(
            select(Interaction.business_id, Interaction.kind)
            .where(Interaction.business_id.in_(live)).distinct()):
        inputs[business_id].interaction_kinds.add(kind)
    raws: dict[int, list] = {}
    for business_id, raw in db.execute(
            select(BusinessSource.business_id, BusinessSource.raw)
            .where(BusinessSource.business_id.in_(live), BusinessSource.raw.is_not(None))
            .order_by(BusinessSource.business_id, BusinessSource.id)):
        raws.setdefault(business_id, []).append(raw)
    for business_id, items in raws.items():
        inputs[business_id].osm_tags = merged_tags(items)
    return inputs, updated


# ---------- calculate and store ----------

def calculate(db: Session, ids: Iterable[int], rules: Optional[ScoringRules] = None
              ) -> dict[int, ScoreResult]:
    """Scores of the live leads among ids, not stored."""
    rules = rules or load_rules(db)
    inputs, _ = load_inputs(db, ids)
    return {business_id: evaluate(item, rules) for business_id, item in inputs.items()}


def store(db: Session, ids: Iterable[int], rules: Optional[ScoringRules] = None, *,
          commit: bool = True) -> int:
    """Recalculate and save the scores of ids (rows of merged / deleted leads are removed).
    Returns the number of saved rows."""
    ids = sorted({int(i) for i in ids if i})
    if not ids:
        return 0
    rules = rules or load_rules(db)
    saved = 0
    for start in range(0, len(ids), BATCH):
        chunk = ids[start:start + BATCH]
        inputs, updated = load_inputs(db, chunk)
        now = utcnow()
        values = []
        for business_id, item in inputs.items():
            result = evaluate(item, rules)
            changed = as_utc(updated.get(business_id))
            values.append({
                "business_id": business_id, "score": result.score, "tier": result.tier,
                "completeness": result.completeness, "breakdown": result.breakdown(),
                "rules_version": rules.version,
                # never older than the lead's updated_at, so the row is not stale again
                "computed_at": max(now, changed) if changed else now,
            })
        db.execute(delete(LeadScore).where(LeadScore.business_id.in_(chunk)))
        if values:
            db.execute(insert(LeadScore), values)
        saved += len(values)
    if commit:
        db.commit()
    return saved


def _stale_condition(version: str):
    return or_(LeadScore.business_id.is_(None), LeadScore.rules_version != version,
               LeadScore.computed_at < Business.updated_at)


def stale_ids(db: Session, version: str, limit: int = BATCH) -> list[int]:
    return list(db.scalars(
        select(Business.id).outerjoin(LeadScore, LeadScore.business_id == Business.id)
        .where(*live_conditions(), _stale_condition(version))
        .order_by(Business.id).limit(limit)))


def remove_orphans(db: Session) -> int:
    """Score rows of merged or deleted businesses."""
    gone = select(Business.id).where(or_(Business.is_deleted.is_(True),
                                         Business.merged_into_id.is_not(None)))
    result = db.execute(delete(LeadScore).where(LeadScore.business_id.in_(gone)))
    return result.rowcount or 0


def refresh_stale(db: Session, *, limit: Optional[int] = None, stop=None) -> int:
    """Recalculate stale scores in batches until none is left. Returns how many."""
    if not ready(db):
        return 0
    rules = load_rules(db)
    remove_orphans(db)
    db.commit()
    done, previous = 0, None
    while True:
        ids = stale_ids(db, rules.version, BATCH)
        if not ids or ids == previous:
            break
        store(db, ids, rules)
        done += len(ids)
        previous = ids
        if (limit is not None and done >= limit) or (stop is not None and stop.is_set()):
            break
    return done


# ---------- read ----------

def scores_for(db: Session, ids: list[int]) -> dict[int, tuple[int, str]]:
    """{business_id: (score, tier)} of stored rows (any version). Empty before 0008."""
    if not ids or not ready(db):
        return {}
    return {row.business_id: (row.score, row.tier) for row in db.execute(
        select(LeadScore.business_id, LeadScore.score, LeadScore.tier)
        .where(LeadScore.business_id.in_(ids)))}


def current_scores(db: Session, ids: list[int], rules: Optional[ScoringRules] = None
                   ) -> dict[int, tuple[int, str]]:
    """{business_id: (score, tier)} of the live leads among ids as score_detail explains
    them now: a fresh stored row (same rules, not older than the lead's updated_at) is
    used as it is, missing or stale ones are calculated (not stored). Stage 12.3: the
    Excel export no longer recalculates every lead."""
    if not ids:
        return {}
    rules = rules or load_rules(db)
    found: dict[int, tuple[int, str]] = {}
    for business_id, score, tier, version, computed_at, updated in db.execute(
            select(LeadScore.business_id, LeadScore.score, LeadScore.tier,
                   LeadScore.rules_version, LeadScore.computed_at, Business.updated_at)
            .join(Business, Business.id == LeadScore.business_id)
            .where(LeadScore.business_id.in_(ids), *live_conditions())):
        changed = as_utc(updated)
        if version == rules.version and (changed is None or as_utc(computed_at) >= changed):
            found[business_id] = (score, tier)
    missing = [business_id for business_id in ids if business_id not in found]
    if missing:
        for business_id, result in calculate(db, missing, rules).items():
            found[business_id] = (result.score, result.tier)
    return found


def _out(business_id: int, result: ScoreResult, *, version: str,
         computed_at: Optional[datetime], fresh: bool) -> ScoreOut:
    return ScoreOut(
        business_id=business_id, score=result.score, tier=result.tier,
        tier_label=ScoreTier.LABELS.get(result.tier, result.tier),
        completeness=result.completeness, excluded_reason=result.excluded_reason,
        factors=[FactorOut(**f) for f in result.factors],
        penalties=[FactorOut(**p) for p in result.penalties],
        rules_version=version, computed_at=as_utc(computed_at), fresh=fresh,
    )


def score_detail(db: Session, business_id: int) -> Optional[ScoreOut]:
    """The card's explanation. A missing or stale row is calculated now (not stored:
    the refresher stores it), so the card always explains the current data."""
    if not ready(db):
        return None
    rules = load_rules(db)
    row = db.execute(
        select(LeadScore, Business.updated_at)
        .join(Business, Business.id == LeadScore.business_id)
        .where(LeadScore.business_id == business_id)).first()
    if row is not None:
        score, updated = row
        changed = as_utc(updated)
        fresh = score.rules_version == rules.version and (
            changed is None or as_utc(score.computed_at) >= changed)
        if fresh and isinstance(score.breakdown, dict):
            data = score.breakdown
            result = ScoreResult(business_id, score.score, score.tier, score.completeness,
                                 list(data.get("factors") or []),
                                 list(data.get("penalties") or []),
                                 data.get("excluded_reason"))
            return _out(business_id, result, version=score.rules_version,
                        computed_at=score.computed_at, fresh=True)
    result = calculate(db, [business_id], rules).get(business_id)
    if result is None:
        return None
    return _out(business_id, result, version=rules.version, computed_at=utcnow(), fresh=False)


def status(db: Session, *, running: bool = False, background: bool = False,
           last_run_at: Optional[datetime] = None) -> ScoringStatus:
    if not ready(db):
        return ScoringStatus(ready=False)
    rules = load_rules(db)
    total = db.scalar(select(func.count(Business.id)).where(*live_conditions())) or 0
    stale = db.scalar(
        select(func.count(Business.id))
        .outerjoin(LeadScore, LeadScore.business_id == Business.id)
        .where(*live_conditions(), _stale_condition(rules.version))) or 0
    tiers = dict(db.execute(
        select(LeadScore.tier, func.count(LeadScore.business_id))
        .join(Business, Business.id == LeadScore.business_id)
        .where(*live_conditions()).group_by(LeadScore.tier)).all())
    return ScoringStatus(
        ready=True, total=total, scored=max(0, total - stale), stale=stale, running=running,
        background=background, rules_version=rules.version, last_run_at=as_utc(last_run_at),
        tiers={tier: tiers.get(tier, 0) for tier in ScoreTier.ALL},
    )
