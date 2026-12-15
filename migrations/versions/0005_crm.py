"""crm: CRM status and priority, interactions, reminders, activity log, contact soft delete

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-10

Existing data is kept:
- businesses gets crm_status (NOT NULL, 'NEW' for every existing row) and priority
  (NOT NULL, 'MEDIUM'). website_status and the verification history are not touched;
- contacts gets deleted_at (NULL = live). No existing contact changes;
- new tables interactions, reminders, activity_log (business_id ON DELETE CASCADE).
Downgrade drops only what this revision added.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column(
            "crm_status", sa.String(length=30), nullable=False, server_default=sa.text("'NEW'")
        ))
        batch.add_column(sa.Column(
            "priority", sa.String(length=20), nullable=False, server_default=sa.text("'MEDIUM'")
        ))
        batch.create_index(
            batch.f("ix_businesses_crm_status_priority"), ["crm_status", "priority"],
            unique=False,
        )
        batch.create_index(batch.f("ix_businesses_priority"), ["priority"], unique=False)

    with op.batch_alter_table("contacts") as batch:
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "interactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_interactions_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interactions")),
    )
    op.create_index(
        op.f("ix_interactions_business_id_occurred_at"), "interactions",
        ["business_id", "occurred_at"], unique=False,
    )

    op.create_table(
        "reminders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.String(length=1000), nullable=False),
        sa.Column("is_done", sa.Boolean(), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_reminders_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reminders")),
    )
    op.create_index(
        op.f("ix_reminders_is_done_due_at"), "reminders", ["is_done", "due_at"], unique=False
    )
    op.create_index(
        op.f("ix_reminders_business_id_is_done_due_at"), "reminders",
        ["business_id", "is_done", "due_at"], unique=False,
    )

    op.create_table(
        "activity_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=True),
        sa.Column("entity_type", sa.String(length=30), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("field", sa.String(length=40), nullable=True),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("actor", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_activity_log_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_activity_log")),
    )
    op.create_index(
        op.f("ix_activity_log_business_id_created_at"), "activity_log",
        ["business_id", "created_at"], unique=False,
    )
    op.create_index(
        op.f("ix_activity_log_created_at"), "activity_log", ["created_at"], unique=False
    )
    op.create_index(op.f("ix_activity_log_field"), "activity_log", ["field"], unique=False)


def downgrade() -> None:
    op.drop_table("activity_log")
    op.drop_table("reminders")
    op.drop_table("interactions")
    with op.batch_alter_table("contacts") as batch:
        batch.drop_column("deleted_at")
    with op.batch_alter_table("businesses") as batch:
        batch.drop_index(batch.f("ix_businesses_priority"))
        batch.drop_index(batch.f("ix_businesses_crm_status_priority"))
        batch.drop_column("priority")
        batch.drop_column("crm_status")
