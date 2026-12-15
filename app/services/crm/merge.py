"""CRM part of merging duplicates (called by deduplication.service.merge_businesses).

The record that stays (keep) gets everything of the merged one (drop):
- interactions, reminders and activity history move to keep, nothing is deleted;
- CRM status: DO_NOT_CONTACT on either side wins (a "do not contact" request is never
  lost); otherwise if keep is still NEW it takes drop's status;
- priority: the higher of the two;
- demo sites (stage 9) move to keep with their content unchanged;
- tags (stage 11.1) move to keep (a tag both had stays once);
- deals and commercial proposals (stage 11.5) move to keep;
- public demo pages and client feedback (stage 11.6) move to keep.
Each change is written to activity_log of keep. A plain automatic merge of a freshly
found business (no CRM data, default status and priority) changes nothing and logs
nothing, so discovery runs do not flood the history.
"""
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import ActivityLog, Business, Interaction, Reminder
from app.models.crm import ActivityEntity, CrmStatus, Priority
from app.services.crm import activity
from app.services.crm.rules import close_open_reminders
from app.services.demo_studio.ownership import move_demos

ACTOR = "merge"


def merge_crm(db: Session, *, keep: Business, drop: Business) -> None:
    moved = 0
    for model in (Interaction, Reminder, ActivityLog):
        result = db.execute(
            update(model).where(model.business_id == drop.id)
            .values(business_id=keep.id).execution_options(synchronize_session=False)
        )
        moved += result.rowcount or 0
    demos = move_demos(db, keep_id=keep.id, drop_id=drop.id)
    moved += len(demos)
    from app.services.crm.tags import move_tags  # late import: tags -> common -> merge

    moved += move_tags(db, keep_id=keep.id, drop_id=drop.id)  # stage 11.1
    from app.services.sales import common as sales_common  # late import: sales -> crm

    if sales_common.ready(db):  # stage 11.5 (migration 0012)
        from app.services.sales.proposals import move_sales

        moved += move_sales(db, keep_id=keep.id, drop_id=drop.id)
    from app.services.publishing import common as publishing_common  # stage 11.6 (0013)

    if publishing_common.ready(db):
        from app.models.publishing import DemoFeedback, DemoPublication

        for model in (DemoPublication, DemoFeedback):
            result = db.execute(
                update(model).where(model.business_id == drop.id)
                .values(business_id=keep.id).execution_options(synchronize_session=False))
            moved += result.rowcount or 0

    keep_status = keep.crm_status or CrmStatus.NEW
    drop_status = drop.crm_status or CrmStatus.NEW
    status = keep_status
    if CrmStatus.DO_NOT_CONTACT in (keep_status, drop_status):
        status = CrmStatus.DO_NOT_CONTACT
    elif keep_status == CrmStatus.NEW and drop_status != CrmStatus.NEW:
        status = drop_status
    keep_priority = keep.priority or Priority.DEFAULT
    drop_priority = drop.priority or Priority.DEFAULT
    priority = max(keep_priority, drop_priority, key=lambda value: Priority.RANK.get(value, 1))

    if moved or status != keep_status or priority != keep_priority:
        activity.log(db, keep.id, ActivityEntity.BUSINESS, "merged", entity_id=keep.id,
                     new=f"#{drop.id} {drop.name}", actor=ACTOR)
    for demo in demos:
        activity.log(db, keep.id, ActivityEntity.DEMO, "moved", entity_id=demo.id,
                     new=demo.title, actor=ACTOR)
    if status != keep_status:
        keep.crm_status = status
        activity.log(db, keep.id, ActivityEntity.BUSINESS, "updated", entity_id=keep.id,
                     field="crm_status", old=keep_status, new=status, actor=ACTOR)
    if priority != keep_priority:
        keep.priority = priority
        activity.log(db, keep.id, ActivityEntity.BUSINESS, "updated", entity_id=keep.id,
                     field="priority", old=keep_priority, new=priority, actor=ACTOR)
    db.flush()
    if status == CrmStatus.DO_NOT_CONTACT:
        close_open_reminders(db, keep.id, actor=ACTOR)
