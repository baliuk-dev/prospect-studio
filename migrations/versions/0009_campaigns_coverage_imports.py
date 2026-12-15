"""stage 11.2: search campaigns and their runs, search coverage, import batches

Revision ID: 0009
Revises: 0008
Create Date: 2027-03-01

Additive only: four new tables. No existing table, column or row is changed.

- campaigns / campaign_runs: saved searches (places x categories) with an optional
  schedule, and every run of the pipeline "search -> website verification -> score";
- search_coverage: when a place x category was searched last. Filled from the existing
  search jobs (the finished part of every DISCOVERY job), so the market coverage matrix
  knows the searches made before the upgrade too;
- import_batches: uploaded CSV / Excel files with the column mapping and the report.

Downgrade drops only these tables (campaigns and import reports are user data: the app
makes a backup before a migration).
"""
import json
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "campaigns",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("place_ids", sa.JSON(), nullable=False),
        sa.Column("category_ids", sa.JSON(), nullable=False),
        sa.Column("verify", sa.Boolean(), nullable=False),
        sa.Column("recheck", sa.Boolean(), nullable=False),
        sa.Column("schedule_days", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_campaigns")),
    )
    op.create_index("ix_campaigns_is_active_next_run_at", "campaigns",
                    ["is_active", "next_run_at"], unique=False)

    op.create_table(
        "campaign_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("campaign_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        sa.Column("discovery_job_id", sa.Integer(), nullable=True),
        sa.Column("verification_job_id", sa.Integer(), nullable=True),
        sa.Column("business_ids", sa.JSON(), nullable=True),
        sa.Column("stats", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"],
                                name=op.f("fk_campaign_runs_campaign_id_campaigns"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["discovery_job_id"], ["jobs.id"],
                                name=op.f("fk_campaign_runs_discovery_job_id_jobs"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["verification_job_id"], ["jobs.id"],
                                name=op.f("fk_campaign_runs_verification_job_id_jobs"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_campaign_runs")),
    )
    op.create_index("ix_campaign_runs_campaign_id_started_at", "campaign_runs",
                    ["campaign_id", "started_at"], unique=False)
    op.create_index("ix_campaign_runs_status", "campaign_runs", ["status"], unique=False)

    op.create_table(
        "search_coverage",
        sa.Column("place_id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("last_searched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_job_id", sa.Integer(), nullable=True),
        sa.Column("last_received", sa.Integer(), nullable=False),
        sa.Column("searches", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"],
                                name=op.f("fk_search_coverage_category_id_categories"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["place_id"], ["geo_places.id"],
                                name=op.f("fk_search_coverage_place_id_geo_places"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("place_id", "category_id", name=op.f("pk_search_coverage")),
    )
    op.create_index("ix_search_coverage_category_id", "search_coverage", ["category_id"],
                    unique=False)

    op.create_table(
        "import_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("file_kind", sa.String(length=10), nullable=False),
        sa.Column("stored_name", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("columns", sa.JSON(), nullable=True),
        sa.Column("mapping", sa.JSON(), nullable=True),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("total_rows", sa.Integer(), nullable=False),
        sa.Column("created_count", sa.Integer(), nullable=False),
        sa.Column("updated_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("error_count", sa.Integer(), nullable=False),
        sa.Column("report", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_batches")),
    )
    op.create_index("ix_import_batches_created_at", "import_batches", ["created_at"],
                    unique=False)

    if not context.is_offline_mode():  # --sql only prints the DDL; there are no rows to read
        _coverage_from_jobs()


def _load(value):
    if value is None or isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _coverage_from_jobs() -> None:
    """The searched part of every DISCOVERY job -> search_coverage (latest job wins)."""
    bind = op.get_bind()
    places = {row[0] for row in bind.execute(sa.text("SELECT id FROM geo_places"))}
    categories = {row[0] for row in bind.execute(sa.text("SELECT id FROM categories"))}
    jobs = bind.execute(sa.text(
        "SELECT id, cursor, finished_at, heartbeat_at, started_at, created_at FROM jobs "
        "WHERE type = 'DISCOVERY' AND cursor IS NOT NULL ORDER BY id"))
    coverage: dict = {}
    for job_id, cursor, finished, heartbeat, started, created in jobs:
        cursor = _load(cursor)
        if not isinstance(cursor, dict) or not isinstance(cursor.get("units"), list):
            continue
        try:
            done = int(cursor.get("next") or 0)
        except (TypeError, ValueError):
            continue
        when = finished or heartbeat or started or created
        if when is None:
            continue
        for unit in cursor["units"][:done]:
            if not (isinstance(unit, list) and len(unit) == 2):
                continue
            place_id, category_id = unit
            if place_id not in places or category_id not in categories:
                continue
            previous = coverage.get((place_id, category_id))
            coverage[(place_id, category_id)] = {
                "place_id": place_id, "category_id": category_id, "last_searched_at": when,
                "last_job_id": job_id, "last_received": 0,
                "searches": (previous["searches"] if previous else 0) + 1,
            }
    if not coverage:
        return
    table = sa.table(
        "search_coverage", sa.column("place_id", sa.Integer()),
        sa.column("category_id", sa.Integer()),
        sa.column("last_searched_at", sa.DateTime(timezone=True)),
        sa.column("last_job_id", sa.Integer()), sa.column("last_received", sa.Integer()),
        sa.column("searches", sa.Integer()))
    rows = []
    for row in coverage.values():
        when = row["last_searched_at"]
        if isinstance(when, str):
            try:
                when = datetime.fromisoformat(when)
            except ValueError:
                when = datetime.now(timezone.utc)
        row["last_searched_at"] = when
        rows.append(row)
    op.bulk_insert(table, rows)


def downgrade() -> None:
    op.drop_index("ix_import_batches_created_at", table_name="import_batches")
    op.drop_table("import_batches")
    op.drop_index("ix_search_coverage_category_id", table_name="search_coverage")
    op.drop_table("search_coverage")
    op.drop_index("ix_campaign_runs_status", table_name="campaign_runs")
    op.drop_index("ix_campaign_runs_campaign_id_started_at", table_name="campaign_runs")
    op.drop_table("campaign_runs")
    op.drop_index("ix_campaigns_is_active_next_run_at", table_name="campaigns")
    op.drop_table("campaigns")
