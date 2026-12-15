"""website verification: website_checks, website_check_evidence, business website summary

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-03

contacts already exists (0003) and is not touched here.
businesses gets the latest verification summary: website_status,
website_confidence, website_checked_at (all NULL = not checked yet).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("website_status", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("website_confidence", sa.Float(), nullable=True))
        batch.add_column(
            sa.Column("website_checked_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.create_index(
            batch.f("ix_businesses_website_status"), ["website_status"], unique=False
        )

    op.create_table(
        "website_checks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("triggered_by", sa.String(length=20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("selected_url", sa.String(length=1000), nullable=True),
        sa.Column("found_urls", sa.JSON(), nullable=True),
        sa.Column("checked_domains", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_website_checks_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"],
            name=op.f("fk_website_checks_job_id_jobs"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_website_checks")),
    )
    op.create_index(
        op.f("ix_website_checks_business_id_started_at"), "website_checks",
        ["business_id", "started_at"], unique=False,
    )
    op.create_index(op.f("ix_website_checks_status"), "website_checks", ["status"], unique=False)
    op.create_index(op.f("ix_website_checks_job_id"), "website_checks", ["job_id"], unique=False)

    op.create_table(
        "website_check_evidence",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("check_id", sa.Integer(), nullable=False),
        sa.Column("step", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=True),
        sa.Column("query", sa.String(length=500), nullable=True),
        sa.Column("url", sa.String(length=2000), nullable=True),
        sa.Column("final_url", sa.String(length=2000), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("redirect_chain", sa.JSON(), nullable=True),
        sa.Column("classification", sa.String(length=20), nullable=True),
        sa.Column("matches", sa.JSON(), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["check_id"], ["website_checks.id"],
            name=op.f("fk_website_check_evidence_check_id_website_checks"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_website_check_evidence")),
    )
    op.create_index(
        op.f("ix_website_check_evidence_check_id"), "website_check_evidence",
        ["check_id"], unique=False,
    )
    op.create_index(
        op.f("ix_website_check_evidence_classification"), "website_check_evidence",
        ["classification"], unique=False,
    )


def downgrade() -> None:
    op.drop_table("website_check_evidence")
    op.drop_table("website_checks")
    with op.batch_alter_table("businesses") as batch:
        batch.drop_index(batch.f("ix_businesses_website_status"))
        batch.drop_column("website_checked_at")
        batch.drop_column("website_confidence")
        batch.drop_column("website_status")

