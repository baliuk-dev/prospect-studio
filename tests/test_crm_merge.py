"""Merging duplicates keeps the CRM work of both records (stage 7 part of the merge)."""
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models import ActivityLog, Business, Interaction, Reminder
from app.models.mixins import utcnow
from app.services.deduplication.service import merge_businesses
from tests.verification_jobs_data import add_business


@pytest.fixture()
def pair(db):
    keep = add_business(db, "Кава на розі")
    drop = add_business(db, "Кава на розі", phone="+380501112233")
    return keep, drop


def crm_rows(db, business_id):
    return {
        model.__name__: db.scalar(select(func.count(model.id))
                                  .where(model.business_id == business_id))
        for model in (Interaction, Reminder, ActivityLog)
    }


def test_merge_moves_interactions_reminders_and_history(db, pair):
    keep, drop = pair
    drop.crm_status, drop.priority = "CONTACTED", "HIGH"
    db.add(Interaction(business_id=drop.id, kind="CALL", text="Дзвінок", occurred_at=utcnow()))
    db.add(Reminder(business_id=drop.id, due_at=utcnow() + timedelta(days=1), text="Передзвонити",
                    is_done=False))
    db.add(ActivityLog(business_id=drop.id, entity_type="business", action="updated",
                       field="crm_status", old_value="NEW", new_value="CONTACTED", actor="user"))
    db.commit()

    merge_businesses(db, keep=keep, drop=drop)
    db.commit()

    assert crm_rows(db, drop.id) == {"Interaction": 0, "Reminder": 0, "ActivityLog": 0}
    moved = crm_rows(db, keep.id)
    assert moved["Interaction"] == 1 and moved["Reminder"] == 1
    assert (keep.crm_status, keep.priority) == ("CONTACTED", "HIGH")
    log = db.scalars(select(ActivityLog).where(ActivityLog.business_id == keep.id,
                                               ActivityLog.actor == "merge")).all()
    assert {entry.action for entry in log} == {"merged", "updated"}
    assert drop.merged_into_id == keep.id


def test_do_not_contact_always_survives_a_merge(db, pair):
    keep, drop = pair
    keep.crm_status = "INTERESTED"
    drop.crm_status = "DO_NOT_CONTACT"
    db.add(Reminder(business_id=keep.id, due_at=utcnow() + timedelta(hours=3), text="Дзвінок",
                    is_done=False))
    db.commit()

    merge_businesses(db, keep=keep, drop=drop)
    db.commit()

    assert keep.crm_status == "DO_NOT_CONTACT"
    reminders = db.scalars(select(Reminder).where(Reminder.business_id == keep.id)).all()
    assert reminders and all(r.is_done for r in reminders)


def test_keep_status_wins_unless_it_is_new(db, pair):
    keep, drop = pair
    keep.crm_status, keep.priority = "CLIENT", "URGENT"
    drop.crm_status, drop.priority = "REJECTED", "LOW"
    db.commit()

    merge_businesses(db, keep=keep, drop=drop)
    db.commit()
    assert (keep.crm_status, keep.priority) == ("CLIENT", "URGENT")


def test_a_plain_automatic_merge_logs_nothing(db, pair):
    keep, drop = pair
    merge_businesses(db, keep=keep, drop=drop)
    db.commit()
    assert db.scalar(select(func.count(ActivityLog.id))) == 0
    assert (keep.crm_status, keep.priority) == ("NEW", "MEDIUM")
    assert db.get(Business, drop.id).is_deleted is True
