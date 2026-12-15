"""stage 11.6: public demos (publications on the separate public server) and client feedback

Revision ID: 0013
Revises: 0012
Create Date: 2027-06-01

Only new tables (nothing existing changes):
- demo_publications: a demo site exported for the public demo server (token, status,
  feedback on/off, exported revision, imported view counts);
- demo_feedback: client reactions and comments imported from the public server, waiting
  for review (an accepted one points to the inbound interaction it became).
The published files themselves live outside the database (PUBLIC_SITE_DIR); a downgrade
leaves them in place, and the next upgrade does not bring the publications back.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "demo_publications",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("demo_site_id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("feedback_enabled", sa.Boolean(), nullable=False),
        sa.Column("demo_revision", sa.Integer(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("unpublished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("views_count", sa.Integer(), nullable=False),
        sa.Column("last_viewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["demo_site_id"], ["demo_sites.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_demo_publications_demo_site_id", "demo_publications",
                    ["demo_site_id"], unique=True)
    op.create_index("ix_demo_publications_token", "demo_publications", ["token"],
                    unique=True)
    op.create_index("ix_demo_publications_business_id", "demo_publications",
                    ["business_id"])

    op.create_table(
        "demo_feedback",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("remote_uid", sa.String(length=64), nullable=False),
        sa.Column("publication_id", sa.Integer(), nullable=True),
        sa.Column("demo_site_id", sa.Integer(), nullable=True),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("reaction", sa.String(length=20), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column("contact", sa.String(length=200), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("interaction_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["publication_id"], ["demo_publications.id"],
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["demo_site_id"], ["demo_sites.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["interaction_id"], ["interactions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_demo_feedback_remote_uid", "demo_feedback", ["remote_uid"],
                    unique=True)
    op.create_index("ix_demo_feedback_status_id", "demo_feedback", ["status", "id"])
    op.create_index("ix_demo_feedback_business_id", "demo_feedback", ["business_id"])


def downgrade() -> None:
    op.drop_index("ix_demo_feedback_business_id", table_name="demo_feedback")
    op.drop_index("ix_demo_feedback_status_id", table_name="demo_feedback")
    op.drop_index("ix_demo_feedback_remote_uid", table_name="demo_feedback")
    op.drop_table("demo_feedback")
    op.drop_index("ix_demo_publications_business_id", table_name="demo_publications")
    op.drop_index("ix_demo_publications_token", table_name="demo_publications")
    op.drop_index("ix_demo_publications_demo_site_id", table_name="demo_publications")
    op.drop_table("demo_publications")
