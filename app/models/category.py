"""Business categories with source tags and search phrases."""
from sqlalchemy import Boolean, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.mixins import TimestampMixin


class Category(TimestampMixin, Base):
    __tablename__ = "categories"
    __table_args__ = (
        Index("ix_categories_slug", "slug", unique=True),
        Index("ix_categories_name_search", "name_search", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64))
    name_uk: Mapped[str] = mapped_column(String(120))
    name_search: Mapped[str] = mapped_column(String(120))
    is_custom: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    tags: Mapped[list["CategorySourceTag"]] = relationship(
        back_populates="category",
        cascade="all, delete-orphan",
        order_by="CategorySourceTag.id",
    )
    phrases: Mapped[list["CategorySearchPhrase"]] = relationship(
        back_populates="category",
        cascade="all, delete-orphan",
        order_by="CategorySearchPhrase.id",
    )


class CategorySourceTag(Base):
    """A source tag. A business matches a category if ANY of its tags match.

    tag_value "*" means "any value of the key".
    """

    __tablename__ = "category_source_tags"
    __table_args__ = (
        Index(
            "ix_category_source_tags_unique",
            "category_id", "source", "tag_key", "tag_value",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(30))
    tag_key: Mapped[str] = mapped_column(String(64))
    tag_value: Mapped[str] = mapped_column(String(100))

    category: Mapped["Category"] = relationship(back_populates="tags")


class CategorySearchPhrase(Base):
    __tablename__ = "category_search_phrases"
    __table_args__ = (
        Index("ix_category_search_phrases_unique", "category_id", "phrase_search", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    phrase: Mapped[str] = mapped_column(String(100))
    phrase_search: Mapped[str] = mapped_column(String(100))

    category: Mapped["Category"] = relationship(back_populates="phrases")

