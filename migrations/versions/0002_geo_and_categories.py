"""geography (KATOTTG) and business categories

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-01

Default categories are seeded here (not at application start), so a default
category that the user deletes or disables does not come back by itself.
The OSM tag mapping is preliminary and is verified with real queries in stage 5.
"""
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (slug, name, sort_order, [(tag_key, tag_value)], [phrases]); tag_value "*" = any value
DEFAULT_CATEGORIES = [
    ("cafe", "Кафе", 10,
     [("amenity", "cafe"), ("amenity", "fast_food")], ["кафе", "cafe"]),
    ("restaurant", "Ресторани", 20,
     [("amenity", "restaurant")], ["ресторан", "restaurant"]),
    ("coffee-shop", "Кав'ярні", 30,
     [("cuisine", "coffee_shop"), ("shop", "coffee")], ["кав'ярня", "coffee shop"]),
    ("barbershop", "Барбершопи", 40,
     [("shop", "hairdresser")], ["барбершоп", "barbershop", "barber"]),
    ("beauty-salon", "Салони краси", 50,
     [("shop", "beauty")], ["салон краси", "beauty salon"]),
    ("hairdresser", "Перукарні", 60,
     [("shop", "hairdresser")], ["перукарня", "hairdresser"]),
    ("dentist", "Стоматології", 70,
     [("amenity", "dentist"), ("healthcare", "dentist")], ["стоматологія", "dentist"]),
    ("medical-center", "Медичні центри", 80,
     [("amenity", "clinic"), ("amenity", "doctors")], ["медичний центр", "клініка", "clinic"]),
    ("car-service", "Автосервіси", 90,
     [("shop", "car_repair")], ["автосервіс", "car service"]),
    ("car-wash", "Автомийки", 100,
     [("amenity", "car_wash")], ["автомийка", "car wash"]),
    ("hotel", "Готелі", 110,
     [("tourism", "hotel"), ("tourism", "motel"), ("tourism", "guest_house"),
      ("tourism", "hostel")], ["готель", "hotel"]),
    ("shop", "Магазини", 120,
     [("shop", "convenience"), ("shop", "general"), ("shop", "clothes"),
      ("shop", "shoes"), ("shop", "florist"), ("shop", "gift"),
      ("shop", "electronics"), ("shop", "cosmetics")], ["магазин", "shop"]),
    ("fitness", "Фітнес-клуби", 130,
     [("leisure", "fitness_centre"), ("leisure", "sports_centre")], ["фітнес", "gym"]),
    ("legal", "Юридичні послуги", 140,
     [("office", "lawyer"), ("office", "notary")],
     ["юридичні послуги", "адвокат", "нотаріус"]),
    ("construction", "Будівельні компанії", 150,
     [("office", "construction_company"), ("craft", "builder")],
     ["будівельна компанія", "будівництво"]),
    ("other-services", "Інші послуги", 999, [], []),
]


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def upgrade() -> None:
    op.create_table(
        "geo_imports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=True),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rows_read", sa.Integer(), nullable=False),
        sa.Column("places_in_file", sa.Integer(), nullable=False),
        sa.Column("created_count", sa.Integer(), nullable=False),
        sa.Column("updated_count", sa.Integer(), nullable=False),
        sa.Column("unchanged_count", sa.Integer(), nullable=False),
        sa.Column("deactivated_count", sa.Integer(), nullable=False),
        sa.Column("reactivated_count", sa.Integer(), nullable=False),
        sa.Column("skipped_count", sa.Integer(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_geo_imports")),
    )

    op.create_table(
        "geo_places",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("katottg_code", sa.String(length=19), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=1), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("name_en", sa.String(length=255), nullable=True),
        sa.Column("name_search", sa.String(length=255), nullable=False),
        sa.Column("name_sort", sa.String(length=255), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("region_id", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["geo_places.id"],
            name=op.f("fk_geo_places_parent_id_geo_places"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["region_id"], ["geo_places.id"],
            name=op.f("fk_geo_places_region_id_geo_places"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_geo_places")),
    )
    op.create_index(op.f("ix_geo_places_katottg_code"), "geo_places", ["katottg_code"], unique=True)
    op.create_index(op.f("ix_geo_places_name_search"), "geo_places", ["name_search"], unique=False)
    op.create_index(op.f("ix_geo_places_region_id_level"), "geo_places", ["region_id", "level"], unique=False)
    op.create_index(op.f("ix_geo_places_parent_id"), "geo_places", ["parent_id"], unique=False)

    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name_uk", sa.String(length=120), nullable=False),
        sa.Column("name_search", sa.String(length=120), nullable=False),
        sa.Column("is_custom", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categories")),
    )
    op.create_index(op.f("ix_categories_slug"), "categories", ["slug"], unique=True)
    op.create_index(op.f("ix_categories_name_search"), "categories", ["name_search"], unique=True)

    op.create_table(
        "category_source_tags",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("tag_key", sa.String(length=64), nullable=False),
        sa.Column("tag_value", sa.String(length=100), nullable=False),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"],
            name=op.f("fk_category_source_tags_category_id_categories"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_category_source_tags")),
    )
    op.create_index(
        op.f("ix_category_source_tags_unique"),
        "category_source_tags",
        ["category_id", "source", "tag_key", "tag_value"],
        unique=True,
    )

    op.create_table(
        "category_search_phrases",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("phrase", sa.String(length=100), nullable=False),
        sa.Column("phrase_search", sa.String(length=100), nullable=False),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"],
            name=op.f("fk_category_search_phrases_category_id_categories"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_category_search_phrases")),
    )
    op.create_index(
        op.f("ix_category_search_phrases_unique"),
        "category_search_phrases",
        ["category_id", "phrase_search"],
        unique=True,
    )

    _seed_categories()


def _seed_categories() -> None:
    bind = op.get_bind()
    metadata = sa.MetaData()
    categories = sa.Table(
        "categories", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("slug", sa.String),
        sa.Column("name_uk", sa.String),
        sa.Column("name_search", sa.String),
        sa.Column("is_custom", sa.Boolean),
        sa.Column("is_active", sa.Boolean),
        sa.Column("sort_order", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    tags = sa.Table(
        "category_source_tags", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("category_id", sa.Integer),
        sa.Column("source", sa.String),
        sa.Column("tag_key", sa.String),
        sa.Column("tag_value", sa.String),
    )
    phrases = sa.Table(
        "category_search_phrases", metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("category_id", sa.Integer),
        sa.Column("phrase", sa.String),
        sa.Column("phrase_search", sa.String),
    )

    now = datetime.now(timezone.utc)
    for slug, name, sort_order, tag_list, phrase_list in DEFAULT_CATEGORIES:
        result = bind.execute(
            categories.insert().values(
                slug=slug,
                name_uk=name,
                name_search=_norm(name),
                is_custom=False,
                is_active=True,
                sort_order=sort_order,
                created_at=now,
                updated_at=now,
            )
        )
        category_id = result.inserted_primary_key[0]
        if tag_list:
            bind.execute(
                tags.insert(),
                [
                    {"category_id": category_id, "source": "osm", "tag_key": key, "tag_value": value}
                    for key, value in tag_list
                ],
            )
        if phrase_list:
            bind.execute(
                phrases.insert(),
                [
                    {"category_id": category_id, "phrase": text, "phrase_search": _norm(text)}
                    for text in phrase_list
                ],
            )


def downgrade() -> None:
    op.drop_table("category_search_phrases")
    op.drop_table("category_source_tags")
    op.drop_table("categories")
    op.drop_table("geo_places")
    op.drop_table("geo_imports")

