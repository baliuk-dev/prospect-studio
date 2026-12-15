"""The API Literal types and the model constants are one list of values."""
from typing import get_args

import pytest
from pydantic import ValidationError

from app.models.business import ContactType
from app.models.crm import CrmStatus, InteractionKind, Priority
from app.schemas import crm


def test_literals_match_the_model_constants():
    assert get_args(crm.CrmStatusValue) == CrmStatus.ALL
    assert get_args(crm.PriorityValue) == Priority.ALL
    assert get_args(crm.InteractionKindValue) == InteractionKind.ALL
    assert get_args(crm.ContactTypeValue) == ContactType.ALL


def test_every_value_has_a_ukrainian_label():
    for constants in (CrmStatus, Priority, InteractionKind):
        assert set(constants.LABELS) == set(constants.ALL)
    assert set(CrmStatus.IN_WORK) < set(CrmStatus.ALL)
    assert [Priority.RANK[p] for p in Priority.ALL] == sorted(Priority.RANK.values())


def test_bulk_ids_are_unique_and_positive():
    assert crm.BulkIds(business_ids=[3, 1, 3]).business_ids == [3, 1]
    with pytest.raises(ValidationError):
        crm.BulkIds(business_ids=[0])
    with pytest.raises(ValidationError):
        crm.BulkIds(business_ids=[])


def test_text_fields_are_stripped():
    assert crm.LeadCreate(name="  Кава  ", city_name="  ").city_name is None
    assert crm.LeadCreate(name="  Кава  ").name == "Кава"
    with pytest.raises(ValidationError):
        crm.ReminderCreate(due_at="2030-01-01T10:00:00Z", text="   ")
    with pytest.raises(ValidationError):
        crm.ContactUpdate(is_primary=False)
