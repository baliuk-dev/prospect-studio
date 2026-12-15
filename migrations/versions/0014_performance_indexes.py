"""stage 12.3: two indexes measured to pay off (lead list order, today's touches)

Revision ID: 0014
Revises: 0013
Create Date: 2027-07-01

Only new indexes (no table or data changes):
- businesses.updated_at: the lead list opens sorted by "updated, newest first"; with the
  index SQLite reads a page in that order and stops instead of sorting every lead on every
  page (100 000 leads: the page query 33 ms -> 0.3 ms, page 101: 88 -> 16 ms);
- interactions.occurred_at: "touches today" of My Day reads one day instead of every
  interaction (100 000 interactions: 48 ms -> 1.6 ms).
Each takes about 3.5 MB per 100 000 rows and is built in about 0.1 s. Other candidate
indexes were measured and left out (see ARCHITECTURE §26).
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_businesses_updated_at", "businesses", ["updated_at"])
    op.create_index("ix_interactions_occurred_at", "interactions", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_interactions_occurred_at", table_name="interactions")
    op.drop_index("ix_businesses_updated_at", table_name="businesses")
