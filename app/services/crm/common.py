"""Helpers shared by the CRM services."""
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import Business
from app.models.mixins import utcnow
from app.services.verification.views import get_live_business


def live_conditions() -> list:
    """Leads = businesses that are not deleted and not merged into another one."""
    return [Business.is_deleted.is_(False), Business.merged_into_id.is_(None)]


def get_lead(db: Session, business_id: int) -> Business:
    """The live business or 404 (a merged one names the record it was merged into)."""
    return get_live_business(db, business_id)


def touch(db: Session, business_id: int) -> None:
    """A CRM change (contact, interaction, reminder) updates the lead's updated_at."""
    db.execute(
        update(Business).where(Business.id == business_id).values(updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
