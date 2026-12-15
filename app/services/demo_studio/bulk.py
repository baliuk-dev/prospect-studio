"""Demo sites for many leads at once (stage 11.5): one request = at most 50 leads.

Each lead is generated and committed on its own, so one broken lead does not stop the
others; leads that already have a demo (skip_existing), asked not to be contacted, or no
longer exist are skipped. The browser sends the selection in chunks and shows progress.
"""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Business, DemoSite
from app.models.crm import CrmStatus
from app.schemas.demo_studio import DemoCreate
from app.schemas.sales import BulkDemoIn, BulkDemoOut
from app.services.crm.common import live_conditions
from app.services.demo_studio.service import create_demos, ensure_schema

logger = logging.getLogger(__name__)
MAX_ERRORS = 10


def bulk_create(db: Session, data: BulkDemoIn) -> BulkDemoOut:
    ensure_schema(db)
    ids = list(dict.fromkeys(data.business_ids))
    out = BulkDemoOut(created=0)
    leads = {b.id: b for b in db.scalars(select(Business).where(Business.id.in_(ids),
                                                                 *live_conditions()))}
    with_demo = set(db.scalars(select(DemoSite.business_id)
                               .where(DemoSite.business_id.in_(ids)))) \
        if data.skip_existing else set()
    for business_id in ids:
        business = leads.get(business_id)
        if business is None:
            out.skipped_missing += 1
            continue
        if business.crm_status == CrmStatus.DO_NOT_CONTACT:
            out.skipped_dnc += 1
            continue
        if business_id in with_demo:
            out.skipped_existing += 1
            continue
        name = business.name
        try:
            demos = create_demos(db, DemoCreate(business_id=business_id, design=data.design))
        except AppError as exc:
            db.rollback()
            out.failed += 1
            if len(out.errors) < MAX_ERRORS:
                out.errors.append(f"{name}: {exc.message}")
            continue
        except Exception:  # noqa: BLE001 - one broken lead must not stop the rest
            db.rollback()
            logger.exception("Bulk demo generation failed for business %s", business_id)
            out.failed += 1
            if len(out.errors) < MAX_ERRORS:
                out.errors.append(f"{name}: не вдалося згенерувати демо (деталі в журналі)")
            continue
        out.created += len(demos)
        out.demo_ids.extend(d.id for d in demos)
    return out
