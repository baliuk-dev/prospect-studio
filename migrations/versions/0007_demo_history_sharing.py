"""demo studio 1.0: version history, client links, hidden photos

Revision ID: 0007
Revises: 0006
Create Date: 2027-01-15

Only columns are added; no table or row of the CRM / lead data is touched.

- demo_versions: kind (generated / duplicate / initial / save / restore), content_hash
  (sha256 of the spec without business.id: an unchanged save adds no version), revision
  (demo revision after the version) and restored_from (number of the restored version);
- demo_sites: public_created_at / public_disabled_at for the client link /p/{token}
  (the token itself lives in the existing public_slug column, is_public = active);
- demo_assets: deleted_at, a photo removed from the demo but still needed by a version.

Data step (idempotent): existing versions get their kind and hash; every demo whose
current state differs from its latest version (edited on stage 9) gets one more
version "Початкова версія — Stage 9" with the current state, so no demo is left without
a version to return to. Running it again adds nothing: the snapshot is the latest
version and has the same hash. Downgrade drops only the added columns (the extra
version rows stay as ordinary versions).
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INITIAL_NOTE = "Початкова версія — Stage 9"


def content_hash(spec) -> str:
    """The same function as app.services.demo_studio.history.content_hash."""
    data = dict(spec) if isinstance(spec, dict) else {}
    if isinstance(data.get("business"), dict):
        data["business"] = {k: v for k, v in data["business"].items() if k != "id"}
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _kind(note, version_no: int) -> str:
    note = note or ""
    if note.startswith("Копія демо"):
        return "duplicate"
    if note == INITIAL_NOTE:
        return "initial"
    if note.startswith("Відновлено версію"):
        return "restore"
    return "generated" if version_no == 1 else "save"


def upgrade() -> None:
    with op.batch_alter_table("demo_versions") as batch:
        batch.add_column(sa.Column("kind", sa.String(length=20), nullable=False,
                                   server_default=sa.text("'save'")))
        batch.add_column(sa.Column("content_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("restored_from", sa.Integer(), nullable=True))
    with op.batch_alter_table("demo_sites") as batch:
        batch.add_column(sa.Column("public_created_at", sa.DateTime(timezone=True),
                                   nullable=True))
        batch.add_column(sa.Column("public_disabled_at", sa.DateTime(timezone=True),
                                   nullable=True))
    with op.batch_alter_table("demo_assets") as batch:
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))

    initial_snapshots()


def initial_snapshots() -> None:
    bind = op.get_bind()
    sites = sa.table("demo_sites", sa.column("id", sa.Integer),
                     sa.column("site_spec", sa.JSON), sa.column("revision", sa.Integer))
    versions = sa.table(
        "demo_versions", sa.column("id", sa.Integer), sa.column("demo_site_id", sa.Integer),
        sa.column("version_no", sa.Integer), sa.column("site_spec", sa.JSON),
        sa.column("note", sa.String), sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("kind", sa.String), sa.column("content_hash", sa.String),
        sa.column("revision", sa.Integer), sa.column("restored_from", sa.Integer))

    latest: dict = {}
    rows = bind.execute(sa.select(versions.c.id, versions.c.demo_site_id,
                                  versions.c.version_no, versions.c.site_spec,
                                  versions.c.note, versions.c.content_hash)
                        .order_by(versions.c.demo_site_id, versions.c.version_no)).all()
    for row in rows:
        digest = row.content_hash or content_hash(row.site_spec)
        kind = _kind(row.note, row.version_no)
        restored = re.match(r"Відновлено версію (\d+)", row.note or "")
        restored = restored if kind == "restore" else None
        bind.execute(versions.update().where(versions.c.id == row.id)
                     .values(kind=kind, content_hash=digest,
                             restored_from=int(restored.group(1)) if restored else None))
        latest[row.demo_site_id] = (row.version_no, digest)

    now = datetime.now(timezone.utc)
    for site in bind.execute(sa.select(sites.c.id, sites.c.site_spec, sites.c.revision)
                             .order_by(sites.c.id)).all():
        digest = content_hash(site.site_spec)
        number, last = latest.get(site.id, (0, None))
        if last == digest:
            continue
        bind.execute(versions.insert().values(
            demo_site_id=site.id, version_no=number + 1, site_spec=site.site_spec,
            note=INITIAL_NOTE, created_at=now, kind="initial", content_hash=digest,
            revision=site.revision))


def downgrade() -> None:
    with op.batch_alter_table("demo_assets") as batch:
        batch.drop_column("deleted_at")
    with op.batch_alter_table("demo_sites") as batch:
        batch.drop_column("public_disabled_at")
        batch.drop_column("public_created_at")
    with op.batch_alter_table("demo_versions") as batch:
        batch.drop_column("restored_from")
        batch.drop_column("revision")
        batch.drop_column("content_hash")
        batch.drop_column("kind")
