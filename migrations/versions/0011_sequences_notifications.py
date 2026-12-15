"""stage 11.4: sequences of touches, "My day" and in-app notifications

Revision ID: 0011
Revises: 0010
Create Date: 2027-04-01

Only new tables (nothing existing changes):
- sequences, sequence_steps: an ordered list of touches with intervals and stop rules;
- sequence_enrollments: a lead in a sequence (next step, due date, pause / stop reason);
- notifications: the feed of the in-app (browser) notification channel.

Data step: one example sequence built from the starter templates of 0010 (looked up by
name; a deleted template leaves the step without a template). Skipped in --sql mode.
"""
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EXAMPLE = {
    "name": "Знайомство без сайту: 3 дотики",
    "description": ("Приклад: дзвінок, потім повідомлення, якщо не дозвонився, і нагадування "
                    "за кілька днів. Зупиняється, щойно клієнт відповів або змінився статус."),
}
EXAMPLE_STEPS = [
    (0, "PHONE", "Скрипт дзвінка: перший контакт", "Подзвонити й коротко розповісти про ідею"),
    (2, "VIBER", "Знайомство: немає сайту", "Написати у Viber, якщо не вдалося поговорити"),
    (4, "VIBER", "Нагадування після паузи", "Нагадати про себе одним коротким повідомленням"),
]
STOP_STATUSES = ["INTERESTED", "NEGOTIATION", "CLIENT", "REJECTED"]


def _timestamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    sequences = op.create_table(
        "sequences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("stop_on_reply", sa.Boolean(), nullable=False),
        sa.Column("stop_statuses", sa.JSON(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    steps = op.create_table(
        "sequence_steps",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sequence_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("delay_days", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["sequence_id"], ["sequences.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["template_id"], ["message_templates.id"],
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sequence_id", "position",
                            name="uq_sequence_steps_sequence_id_position"),
    )
    op.create_table(
        "sequence_enrollments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sequence_id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("steps_done", sa.Integer(), nullable=False),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stop_reason", sa.String(length=20), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["sequence_id"], ["sequences.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sequence_enrollments_status_next_due_at", "sequence_enrollments",
                    ["status", "next_due_at"])
    op.create_index("ix_sequence_enrollments_business_id_status", "sequence_enrollments",
                    ["business_id", "status"])
    op.create_index("ix_sequence_enrollments_sequence_id_status", "sequence_enrollments",
                    ["sequence_id", "status"])
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.String(length=1000), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("business_id", sa.Integer(), nullable=True),
        sa.Column("dedupe_key", sa.String(length=120), nullable=True),
        sa.Column("channels", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key"),
    )
    op.create_index("ix_notifications_read_at_id", "notifications", ["read_at", "id"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])

    if context.is_offline_mode():
        return
    now = datetime.now(timezone.utc)
    bind = op.get_bind()
    templates = dict(bind.execute(sa.text("SELECT name, id FROM message_templates")).all())
    op.bulk_insert(sequences, [{
        "id": 1, "name": EXAMPLE["name"], "description": EXAMPLE["description"],
        "category_id": None, "is_active": True, "stop_on_reply": True,
        "stop_statuses": STOP_STATUSES, "created_at": now, "updated_at": now}])
    op.bulk_insert(steps, [
        {"sequence_id": 1, "position": index, "delay_days": delay, "channel": channel,
         "template_id": templates.get(template), "title": title,
         "created_at": now, "updated_at": now}
        for index, (delay, channel, template, title) in enumerate(EXAMPLE_STEPS)
    ])


def downgrade() -> None:
    op.drop_index("ix_notifications_created_at", table_name="notifications")
    op.drop_index("ix_notifications_read_at_id", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("ix_sequence_enrollments_sequence_id_status",
                  table_name="sequence_enrollments")
    op.drop_index("ix_sequence_enrollments_business_id_status",
                  table_name="sequence_enrollments")
    op.drop_index("ix_sequence_enrollments_status_next_due_at",
                  table_name="sequence_enrollments")
    op.drop_table("sequence_enrollments")
    op.drop_table("sequence_steps")
    op.drop_table("sequences")
