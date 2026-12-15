"""lead discovery: jobs, businesses, sources, contacts, duplicates

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-02

Also adds the OpenStreetMap match (lat, lon, osm_ref) to geo_places.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("geo_places") as batch:
        batch.add_column(sa.Column("lat", sa.Float(), nullable=True))
        batch.add_column(sa.Column("lon", sa.Float(), nullable=True))
        batch.add_column(sa.Column("osm_ref", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("osm_checked_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("cursor", sa.JSON(), nullable=True),
        sa.Column("progress_total", sa.Integer(), nullable=False),
        sa.Column("progress_done", sa.Integer(), nullable=False),
        sa.Column("found_count", sa.Integer(), nullable=False),
        sa.Column("processed_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("error_count", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("pause_requested", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(op.f("ix_jobs_status"), "jobs", ["status"], unique=False)
    op.create_index(op.f("ix_jobs_type_status"), "jobs", ["type", "status"], unique=False)

    op.create_table(
        "job_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.String(length=10), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"],
            name=op.f("fk_job_events_job_id_jobs"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_events")),
    )
    op.create_index(op.f("ix_job_events_job_id"), "job_events", ["job_id"], unique=False)

    op.create_table(
        "businesses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("name_normalized", sa.String(length=255), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("geo_place_id", sa.Integer(), nullable=True),
        sa.Column("region_name", sa.String(length=255), nullable=True),
        sa.Column("city_name", sa.String(length=255), nullable=True),
        sa.Column("address", sa.String(length=500), nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lon", sa.Float(), nullable=True),
        sa.Column("website_url", sa.String(length=1000), nullable=True),
        sa.Column("merged_into_id", sa.Integer(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"],
            name=op.f("fk_businesses_category_id_categories"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["geo_place_id"], ["geo_places.id"],
            name=op.f("fk_businesses_geo_place_id_geo_places"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["merged_into_id"], ["businesses.id"],
            name=op.f("fk_businesses_merged_into_id_businesses"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_businesses")),
    )
    op.create_index(op.f("ix_businesses_name_normalized"), "businesses", ["name_normalized"], unique=False)
    op.create_index(
        op.f("ix_businesses_geo_place_id_category_id"), "businesses",
        ["geo_place_id", "category_id"], unique=False,
    )
    op.create_index(op.f("ix_businesses_is_deleted"), "businesses", ["is_deleted"], unique=False)

    op.create_table(
        "business_sources",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("source_id", sa.String(length=100), nullable=False),
        sa.Column("source_url", sa.String(length=500), nullable=True),
        sa.Column("raw", sa.JSON(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_business_sources_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"],
            name=op.f("fk_business_sources_job_id_jobs"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_business_sources")),
    )
    op.create_index(
        op.f("ix_business_sources_source_source_id"), "business_sources",
        ["source", "source_id"], unique=True,
    )
    op.create_index(op.f("ix_business_sources_business_id"), "business_sources", ["business_id"], unique=False)
    op.create_index(op.f("ix_business_sources_job_id"), "business_sources", ["job_id"], unique=False)

    op.create_table(
        "contacts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("value_raw", sa.String(length=500), nullable=False),
        sa.Column("value_normalized", sa.String(length=500), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("source_url", sa.String(length=500), nullable=True),
        sa.Column("obtained_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verification_status", sa.String(length=20), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["business_id"], ["businesses.id"],
            name=op.f("fk_contacts_business_id_businesses"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contacts")),
    )
    op.create_index(
        op.f("ix_contacts_type_value_normalized"), "contacts",
        ["type", "value_normalized"], unique=False,
    )
    op.create_index(
        op.f("ix_contacts_business_id_type_value"), "contacts",
        ["business_id", "type", "value_normalized"], unique=True,
    )

    op.create_table(
        "duplicate_candidates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_a_id", sa.Integer(), nullable=False),
        sa.Column("business_b_id", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["business_a_id"], ["businesses.id"],
            name=op.f("fk_duplicate_candidates_business_a_id_businesses"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["business_b_id"], ["businesses.id"],
            name=op.f("fk_duplicate_candidates_business_b_id_businesses"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_duplicate_candidates")),
    )
    op.create_index(
        op.f("ix_duplicate_candidates_pair"), "duplicate_candidates",
        ["business_a_id", "business_b_id"], unique=True,
    )
    op.create_index(op.f("ix_duplicate_candidates_status"), "duplicate_candidates", ["status"], unique=False)


def downgrade() -> None:
    op.drop_table("duplicate_candidates")
    op.drop_table("contacts")
    op.drop_table("business_sources")
    op.drop_table("businesses")
    op.drop_table("job_events")
    op.drop_table("jobs")
    with op.batch_alter_table("geo_places") as batch:
        batch.drop_column("osm_checked_at")
        batch.drop_column("osm_ref")
        batch.drop_column("lon")
        batch.drop_column("lat")

