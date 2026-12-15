"""stage 11.1: lead scores, tags, saved views, an index found by the QA audit

Revision ID: 0008
Revises: 0007
Create Date: 2027-02-01

Additive only: new tables and one new index. No existing table, column or row is
changed, so every lead, contact, note, reminder, CRM status, priority and website status
stays exactly as it was.

- lead_scores: the 0-100 score of a lead with its explanation (a cache: the application
  fills it in the background after the upgrade; nothing is calculated here);
- tags / business_tags: user tags and their links to leads;
- saved_views: named filters of the lead list;
- ix_activity_log_entity_type_entity_id: the "all time" report looked up reminder rows of
  activity_log without an index (6 s on 50 000 leads, 0.6 s with it).

Downgrade drops only these tables and the index (scores are recalculated, tags and views
are user data: make a backup before a downgrade; the app does it before a migration).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "lead_scores",
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("tier", sa.String(length=10), nullable=False),
        sa.Column("completeness", sa.Integer(), nullable=False),
        sa.Column("breakdown", sa.JSON(), nullable=False),
        sa.Column("rules_version", sa.String(length=20), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_lead_scores_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("business_id", name=op.f("pk_lead_scores")),
    )
    op.create_index("ix_lead_scores_score", "lead_scores", ["score"], unique=False)
    op.create_index("ix_lead_scores_tier_score", "lead_scores", ["tier", "score"], unique=False)

    op.create_table(
        "tags",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("name_normalized", sa.String(length=40), nullable=False),
        sa.Column("color", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tags")),
    )
    op.create_index("ix_tags_name_normalized", "tags", ["name_normalized"], unique=True)

    op.create_table(
        "business_tags",
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("tag_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_business_tags_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"], ["tags.id"], name=op.f("fk_business_tags_tag_id_tags"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("business_id", "tag_id", name=op.f("pk_business_tags")),
    )
    op.create_index("ix_business_tags_tag_id", "business_tags", ["tag_id"], unique=False)

    op.create_table(
        "saved_views",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("query", sa.String(length=2000), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("pinned", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_saved_views")),
    )

    op.create_index("ix_activity_log_entity_type_entity_id", "activity_log",
                    ["entity_type", "entity_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_activity_log_entity_type_entity_id", table_name="activity_log")
    op.drop_table("saved_views")
    op.drop_table("business_tags")
    op.drop_table("tags")
    op.drop_table("lead_scores")
