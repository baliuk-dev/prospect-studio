"""stage 11.5: service catalog, deals, commercial proposals with items and status history

Revision ID: 0012
Revises: 0011
Create Date: 2027-05-01

Only new tables (nothing existing changes):
- service_catalog: services and packages with a price in minor units;
- deals: a sale to one lead (stage, amount, probability, expected close date);
- proposals, proposal_items: commercial proposals КП-YYYY-NNNN with lines and totals;
- proposal_status_history: every status change of a proposal.

Data step: five example catalog entries (prices are examples to be edited), also emitted
in --sql mode (plain INSERTs).
"""
import json
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EXAMPLES = [
    ("PACKAGE", "Сайт-візитка", "Сайт на одну сторінку з усім головним про бізнес.",
     ["До 5 розділів: про нас, послуги, ціни, відгуки, контакти", "Адаптація під телефон",
      "Кнопки дзвінка й месенджерів, карта", "Базове SEO й підключення аналітики"],
     "сайт", 800000, "ONE_TIME"),
    ("PACKAGE", "Сайт з каталогом послуг", "Кілька сторінок: послуги з цінами, галерея, заявка.",
     ["До 10 сторінок", "Каталог послуг або меню з цінами", "Галерея робіт",
      "Форма заявки з повідомленням на e-mail", "Адаптація під телефон, базове SEO"],
     "сайт", 1500000, "ONE_TIME"),
    ("SERVICE", "Підтримка сайту", "Дрібні зміни текстів і фото, оновлення, резервні копії.",
     None, "міс", 80000, "MONTHLY"),
    ("EXTRA", "Домен .com.ua на рік", "Реєстрація або продовження доменного імені.",
     None, "рік", 45000, "ONE_TIME"),
    ("EXTRA", "Хостинг на рік", "Розміщення сайту з SSL-сертифікатом.",
     None, "рік", 120000, "ONE_TIME"),
]


def _timestamps():
    return [sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "service_catalog",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("includes", sa.JSON(), nullable=True),
        sa.Column("unit", sa.String(length=30), nullable=False),
        sa.Column("price_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("billing", sa.String(length=20), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_service_catalog_active_position", "service_catalog",
                    ["is_active", "position"])

    op.create_table(
        "deals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("probability", sa.Integer(), nullable=True),
        sa.Column("expected_close_on", sa.Date(), nullable=True),
        sa.Column("demo_site_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("lost_reason", sa.String(length=500), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["demo_site_id"], ["demo_sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_deals_business_id", "deals", ["business_id"])
    op.create_index("ix_deals_stage", "deals", ["stage"])

    op.create_table(
        "proposals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(length=20), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("business_id", sa.Integer(), nullable=False),
        sa.Column("deal_id", sa.Integer(), nullable=True),
        sa.Column("demo_site_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("issued_on", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("intro", sa.Text(), nullable=True),
        sa.Column("terms", sa.Text(), nullable=True),
        sa.Column("discount_kind", sa.String(length=10), nullable=False),
        sa.Column("discount_value", sa.Integer(), nullable=False),
        sa.Column("tax_mode", sa.String(length=10), nullable=False),
        sa.Column("tax_label", sa.String(length=40), nullable=False),
        sa.Column("tax_rate_bp", sa.Integer(), nullable=False),
        sa.Column("subtotal_minor", sa.Integer(), nullable=False),
        sa.Column("discount_minor", sa.Integer(), nullable=False),
        sa.Column("extras_minor", sa.Integer(), nullable=False),
        sa.Column("tax_minor", sa.Integer(), nullable=False),
        sa.Column("total_minor", sa.Integer(), nullable=False),
        sa.Column("monthly_minor", sa.Integer(), nullable=False),
        sa.Column("monthly_tax_minor", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["deal_id"], ["deals.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["demo_site_id"], ["demo_sites.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("number", name="uq_proposals_number"),
        sa.UniqueConstraint("year", "seq", name="uq_proposals_year_seq"),
    )
    op.create_index("ix_proposals_business_id", "proposals", ["business_id"])
    op.create_index("ix_proposals_status", "proposals", ["status"])
    op.create_index("ix_proposals_deal_id", "proposals", ["deal_id"])

    op.create_table(
        "proposal_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("proposal_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("unit", sa.String(length=30), nullable=False),
        sa.Column("quantity_milli", sa.Integer(), nullable=False),
        sa.Column("unit_price_minor", sa.Integer(), nullable=False),
        sa.Column("discount_bp", sa.Integer(), nullable=False),
        sa.Column("billing", sa.String(length=20), nullable=False),
        sa.Column("line_total_minor", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["proposal_id"], ["proposals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["service_id"], ["service_catalog.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_proposal_items_proposal_id", "proposal_items",
                    ["proposal_id", "position"])

    op.create_table(
        "proposal_status_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("proposal_id", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("actor", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["proposal_id"], ["proposals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_proposal_status_history_proposal_id", "proposal_status_history",
                    ["proposal_id", "id"])

    # A plain table (includes as JSON text) so --sql mode can render the INSERTs too.
    rows = sa.table(
        "service_catalog", *(sa.column(name, type_) for name, type_ in (
            ("kind", sa.String()), ("name", sa.String()), ("description", sa.String()),
            ("includes", sa.Text()), ("unit", sa.String()), ("price_minor", sa.Integer()),
            ("currency", sa.String()), ("billing", sa.String()), ("category_id", sa.Integer()),
            ("is_active", sa.Boolean()), ("position", sa.Integer()),
            ("created_at", sa.DateTime(timezone=True)),
            ("updated_at", sa.DateTime(timezone=True)))))
    now = datetime.now(timezone.utc)
    op.bulk_insert(rows, [
        {"kind": kind, "name": name, "description": description,
         "includes": json.dumps(includes, ensure_ascii=False) if includes else None,
         "unit": unit, "price_minor": price, "currency": "UAH", "billing": billing,
         "category_id": None, "is_active": True, "position": index,
         "created_at": now, "updated_at": now}
        for index, (kind, name, description, includes, unit, price, billing)
        in enumerate(EXAMPLES)
    ])


def downgrade() -> None:
    op.drop_index("ix_proposal_status_history_proposal_id",
                  table_name="proposal_status_history")
    op.drop_table("proposal_status_history")
    op.drop_index("ix_proposal_items_proposal_id", table_name="proposal_items")
    op.drop_table("proposal_items")
    op.drop_index("ix_proposals_deal_id", table_name="proposals")
    op.drop_index("ix_proposals_status", table_name="proposals")
    op.drop_index("ix_proposals_business_id", table_name="proposals")
    op.drop_table("proposals")
    op.drop_index("ix_deals_stage", table_name="deals")
    op.drop_index("ix_deals_business_id", table_name="deals")
    op.drop_table("deals")
    op.drop_index("ix_service_catalog_active_position", table_name="service_catalog")
    op.drop_table("service_catalog")
