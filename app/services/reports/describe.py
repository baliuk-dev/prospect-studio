"""Human-readable description of the active lead filters (reports and Excel files)."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category
from app.models.crm import CrmStatus, Priority
from app.models.scoring import ScoreTier
from app.models.verification import WebsiteStatus
from app.schemas.verification import UNCHECKED
from app.services.crm.leads import IN_WORK, LeadFilters

CONTACT_LABELS = {
    "phone": "Є телефон",
    "email": "Є email",
    "social": "Є соцмережа",
    "any": "Є хоч один контакт",
    "none": "Немає контактів",
}
ACTION_LABELS = {
    "overdue": "Прострочена",
    "today": "На сьогодні",
    "planned": "Запланована",
    "none": "Не запланована",
}
INTERACTION_LABELS = {
    "none": "Ще не було",
    "any": "Була",
    "recent": "За останні 7 днів",
    "stale": "Понад 30 днів тому",
}
TIER_FILTER_LABELS = {**ScoreTier.LABELS, ScoreTier.NONE: "Ще не оцінено"}


def status_label(value: str) -> str:
    return "У роботі" if value == IN_WORK else CrmStatus.LABELS.get(value, value)


def website_label(value: str) -> str:
    if value == UNCHECKED:
        return WebsiteStatus.UNCHECKED_LABEL
    return WebsiteStatus.LABELS.get(value, value)


def describe_filters(db: Session, filters: LeadFilters) -> list[tuple[str, str]]:
    """[(label, value)] of every active filter, in the order of the filter form."""
    items: list[tuple[str, str]] = []
    if filters.q:
        items.append(("Пошук", filters.q))
    if filters.job_id:
        from app.models import Job

        job = db.get(Job, filters.job_id)
        title = f" «{job.title}»" if job is not None and job.title else ""
        items.append(("Знайдені пошуком", f"#{filters.job_id}{title}"))
    if filters.region:
        items.append(("Область", filters.region))
    if filters.city:
        items.append(("Місто", filters.city))
    if filters.category_id:
        category = db.get(Category, filters.category_id)
        items.append(("Категорія", category.name_uk if category else f"#{filters.category_id}"))
    if filters.crm_status:
        items.append(("CRM-статус", ", ".join(status_label(v) for v in filters.crm_status)))
    if filters.priority:
        items.append(("Пріоритет", ", ".join(Priority.LABELS.get(v, v)
                                             for v in filters.priority)))
    if filters.website_status:
        items.append(("Статус сайту", website_label(filters.website_status)))
    if filters.contact:
        items.append(("Контакти", CONTACT_LABELS.get(filters.contact, filters.contact)))
    if filters.action:
        items.append(("Наступна дія", ACTION_LABELS.get(filters.action, filters.action)))
    if filters.interaction:
        items.append(("Взаємодія", INTERACTION_LABELS.get(filters.interaction,
                                                          filters.interaction)))
    if filters.score_tier:
        items.append(("Оцінка", ", ".join(TIER_FILTER_LABELS.get(v, v)
                                          for v in filters.score_tier)))
    if filters.score_min is not None:
        items.append(("Бал від", str(filters.score_min)))
    if filters.tags or filters.untagged:
        names = []
        if filters.tags:
            from app.models import Tag

            found = dict(db.execute(select(Tag.id, Tag.name).where(Tag.id.in_(filters.tags))).all())
            names = [found.get(tag_id, f"#{tag_id}") for tag_id in filters.tags]
        if filters.untagged:
            names.append("без міток")
        items.append(("Мітки", ", ".join(names)))
    return items
