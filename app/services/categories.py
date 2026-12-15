"""Business categories: listing, creation, editing, deletion."""
import logging

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.errors import ConflictError, NotFoundError
from app.core.text import normalize_search, slugify
from app.models import Business, Category, CategorySearchPhrase, CategorySourceTag
from app.schemas.categories import CategoryCreate, CategoryOut, CategoryUpdate, TagIn, TagOut

logger = logging.getLogger(__name__)

_LOAD = (selectinload(Category.tags), selectinload(Category.phrases))


def category_out(category: Category) -> CategoryOut:
    return CategoryOut(
        id=category.id,
        slug=category.slug,
        name_uk=category.name_uk,
        is_custom=category.is_custom,
        is_active=category.is_active,
        sort_order=category.sort_order,
        tags=[
            TagOut(source=tag.source, key=tag.tag_key, value=tag.tag_value)
            for tag in category.tags
        ],
        phrases=[phrase.phrase for phrase in category.phrases],
    )


def list_categories(db: Session, *, include_inactive: bool) -> list[Category]:
    statement = select(Category).options(*_LOAD).order_by(Category.sort_order, Category.id)
    if not include_inactive:
        statement = statement.where(Category.is_active.is_(True))
    return list(db.scalars(statement))


def get_category(db: Session, category_id: int) -> Category:
    category = db.scalar(select(Category).options(*_LOAD).where(Category.id == category_id))
    if category is None:
        raise NotFoundError("Категорію не знайдено")
    return category


def _name_taken(db: Session, name_search: str, *, exclude_id: int | None = None) -> bool:
    statement = select(Category.id).where(Category.name_search == name_search)
    if exclude_id is not None:
        statement = statement.where(Category.id != exclude_id)
    return db.scalar(statement) is not None


def _free_slug(db: Session, base: str) -> str:
    slug = base
    counter = 2
    while db.scalar(select(Category.id).where(Category.slug == slug)) is not None:
        slug = f"{base[:55]}-{counter}"
        counter += 1
    return slug


def _sync_tags(category: Category, tags: list[TagIn]) -> None:
    wanted = {(tag.source, tag.key, tag.value) for tag in tags}
    for existing in list(category.tags):
        if (existing.source, existing.tag_key, existing.tag_value) not in wanted:
            category.tags.remove(existing)
    present = {(tag.source, tag.tag_key, tag.tag_value) for tag in category.tags}
    for tag in tags:
        identity = (tag.source, tag.key, tag.value)
        if identity not in present:
            present.add(identity)
            category.tags.append(
                CategorySourceTag(source=tag.source, tag_key=tag.key, tag_value=tag.value)
            )


def _sync_phrases(category: Category, phrases: list[str]) -> None:
    wanted = {normalize_search(text): text for text in phrases}
    for existing in list(category.phrases):
        if existing.phrase_search not in wanted:
            category.phrases.remove(existing)
        elif existing.phrase != wanted[existing.phrase_search]:
            existing.phrase = wanted[existing.phrase_search]
    present = {phrase.phrase_search for phrase in category.phrases}
    for key, text in wanted.items():
        if key not in present:
            category.phrases.append(CategorySearchPhrase(phrase=text, phrase_search=key))


def create_category(db: Session, data: CategoryCreate) -> Category:
    name_search = normalize_search(data.name_uk)
    if _name_taken(db, name_search):
        raise ConflictError("Категорія з такою назвою вже існує")

    if data.slug:
        if db.scalar(select(Category.id).where(Category.slug == data.slug)) is not None:
            raise ConflictError("Категорія з таким slug вже існує")
        slug = data.slug
    else:
        slug = _free_slug(db, slugify(data.name_uk))

    last_order = db.scalar(
        select(func.max(Category.sort_order)).where(Category.sort_order < 900)
    )
    category = Category(
        slug=slug,
        name_uk=data.name_uk,
        name_search=name_search,
        is_custom=True,
        is_active=True,
        sort_order=(last_order or 0) + 10,
    )
    db.add(category)
    _sync_tags(category, data.tags)
    _sync_phrases(category, data.phrases)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Категорія з такою назвою або slug вже існує") from exc
    return category


def update_category(db: Session, category_id: int, data: CategoryUpdate) -> Category:
    category = get_category(db, category_id)
    provided = data.model_fields_set

    if "name_uk" in provided and data.name_uk is not None:
        name_search = normalize_search(data.name_uk)
        if _name_taken(db, name_search, exclude_id=category.id):
            raise ConflictError("Категорія з такою назвою вже існує")
        category.name_uk = data.name_uk
        category.name_search = name_search
    if "is_active" in provided and data.is_active is not None:
        category.is_active = data.is_active
    if "sort_order" in provided and data.sort_order is not None:
        category.sort_order = data.sort_order
    if "tags" in provided and data.tags is not None:
        _sync_tags(category, data.tags)
    if "phrases" in provided and data.phrases is not None:
        _sync_phrases(category, data.phrases)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Не вдалося зберегти категорію: конфлікт даних") from exc
    return category


def delete_category(db: Session, category_id: int) -> None:
    category = get_category(db, category_id)
    if not category.is_custom:
        raise ConflictError(
            "Стандартну категорію не можна видалити. Вимкни її.",
            code="default_category",
        )
    used = db.scalar(select(func.count(Business.id)).where(Business.category_id == category.id))
    if used:
        raise ConflictError(
            f"Категорія використовується бізнесами ({used}). Вимкни її замість видалення.",
            code="category_in_use",
        )
    db.delete(category)
    db.commit()


