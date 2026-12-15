"""demo studio: demo_sites, demo_versions, demo_assets

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01

Only new tables are created; no existing table or row is changed. demo_sites.business_id
references businesses (ON DELETE CASCADE, the same as the CRM tables; businesses are
never deleted by the application, merging moves demos to the record that stays).
Downgrade drops only these three tables (uploaded files in storage/uploads stay on disk).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "demo_sites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("design_system", sa.String(length=40), nullable=False),
        sa.Column("category_template", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False,
                  server_default=sa.text("'DRAFT'")),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("site_spec", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("public_slug", sa.String(length=64), nullable=True),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_demo_sites_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demo_sites")),
    )
    op.create_index(op.f("ix_demo_sites_business_id"), "demo_sites", ["business_id"],
                    unique=False)
    op.create_index(op.f("ix_demo_sites_updated_at"), "demo_sites", ["updated_at"],
                    unique=False)
    op.create_index(op.f("ix_demo_sites_public_slug"), "demo_sites", ["public_slug"],
                    unique=True)

    op.create_table(
        "demo_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("demo_site_id", sa.Integer(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("site_spec", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["demo_site_id"], ["demo_sites.id"],
            name=op.f("fk_demo_versions_demo_site_id_demo_sites"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demo_versions")),
    )
    op.create_index(
        op.f("ix_demo_versions_demo_site_id_version_no"), "demo_versions",
        ["demo_site_id", "version_no"], unique=True,
    )

    op.create_table(
        "demo_assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("demo_site_id", sa.Integer(), nullable=False),
        sa.Column("filename_stored", sa.String(length=80), nullable=False),
        sa.Column("original_name", sa.String(length=255), nullable=False),
        sa.Column("mime", sa.String(length=40), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["demo_site_id"], ["demo_sites.id"],
            name=op.f("fk_demo_assets_demo_site_id_demo_sites"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demo_assets")),
    )
    op.create_index(op.f("ix_demo_assets_demo_site_id"), "demo_assets", ["demo_site_id"],
                    unique=False)
    op.create_index(op.f("ix_demo_assets_filename_stored"), "demo_assets",
                    ["filename_stored"], unique=True)


def downgrade() -> None:
    op.drop_table("demo_assets")
    op.drop_table("demo_versions")
    op.drop_table("demo_sites")
