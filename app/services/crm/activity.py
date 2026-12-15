"""activity_log: write entries and describe them in Ukrainian for the UI."""
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ActivityLog, Business
from app.models.business import ContactType
from app.models.crm import ActivityEntity, CrmStatus, InteractionKind, Priority
from app.models.sales import DealStage, ProposalStatus
from app.schemas.crm import ActivityOut
from app.workers.timeutil import as_utc

MAX_VALUE = 2000

CONTACT_LABELS = {
    ContactType.PHONE: "Телефон", ContactType.EMAIL: "Email",
    ContactType.INSTAGRAM: "Instagram", ContactType.FACEBOOK: "Facebook",
    ContactType.TELEGRAM: "Telegram", ContactType.TIKTOK: "TikTok", ContactType.OTHER: "Інше",
}
FIELD_LABELS = {
    "name": "Назва", "category_id": "Категорія", "city_name": "Місто", "address": "Адреса",
    "website_url": "Сайт", "region_name": "Область",
}


def _clip(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= MAX_VALUE else text[: MAX_VALUE - 1] + "…"


def log(db: Session, business_id: Optional[int], entity_type: str, action: str, *,
        entity_id: Optional[int] = None, field: Optional[str] = None,
        old: Optional[str] = None, new: Optional[str] = None,
        actor: str = "user") -> ActivityLog:
    entry = ActivityLog(
        business_id=business_id, entity_type=entity_type, entity_id=entity_id,
        action=action, field=field, old_value=_clip(old), new_value=_clip(new), actor=actor,
    )
    db.add(entry)
    return entry


def _status(value: Optional[str]) -> str:
    return CrmStatus.LABELS.get(value or "", value or "—")


def _priority(value: Optional[str]) -> str:
    return Priority.LABELS.get(value or "", value or "—")


def _short(value: Optional[str], size: int = 80) -> str:
    text = (value or "").strip().replace("\n", " ")
    return text if len(text) <= size else text[: size - 1] + "…"


def describe(entry: ActivityLog) -> str:
    """One line for the card / dashboard. Only stored values are used."""
    action, old, new = entry.action, entry.old_value, entry.new_value
    if entry.entity_type == ActivityEntity.BUSINESS:
        if entry.field == "crm_status":
            return f"Статус: {_status(old)} → {_status(new)}"
        if entry.field == "priority":
            return f"Пріоритет: {_priority(old)} → {_priority(new)}"
        if action == "created":
            if entry.actor == "import":
                return f"Бізнес імпортовано з файлу: {_short(new)}"
            return "Бізнес додано вручну"
        if action == "merged":
            return f"Об'єднано з дублікатом {new or ''}".strip()
        if entry.field:
            label = FIELD_LABELS.get(entry.field, entry.field)
            return f"{label}: {_short(old) or '—'} → {_short(new) or '—'}"
    if entry.entity_type == ActivityEntity.CONTACT:
        kind = CONTACT_LABELS.get(entry.field or "", entry.field or "контакт")
        texts = {
            "added": f"Додано контакт ({kind}): {_short(new)}",
            "restored": f"Відновлено контакт ({kind}): {_short(new)}",
            "updated": f"Змінено контакт ({kind}): {_short(old)} → {_short(new)}",
            "deleted": f"Видалено контакт ({kind}): {_short(old)}",
            "primary": f"Основний контакт ({kind}): {_short(new)}",
            "verified": f"Контакт перевірено ({kind}): {_short(new)}",
            "unverified": f"Знято позначку «перевірено» ({kind}): {_short(new)}",
        }
        if action in texts:
            return texts[action]
    if entry.entity_type == ActivityEntity.INTERACTION:
        kind = InteractionKind.LABELS.get(entry.field or "", entry.field or "запис")
        texts = {
            "created": f"Новий запис «{kind}»: {_short(new)}",
            "updated": f"Змінено запис «{kind}»: {_short(new)}",
            "deleted": f"Видалено запис «{kind}»: {_short(old)}",
        }
        if action in texts:
            return texts[action]
    if entry.entity_type == ActivityEntity.REMINDER:
        texts = {
            "created": f"Заплановано: {_short(new)}",
            "updated": f"Змінено нагадування: {_short(new)}",
            "rescheduled": "Нагадування перенесено",
            "done": f"Виконано: {_short(new)}",
            "reopened": f"Нагадування знову відкрито: {_short(new)}",
            "deleted": f"Видалено нагадування: {_short(old)}",
            "closed_dnc": f"Нагадування закрито (не контактувати): {_short(old)}",
        }
        if action in texts:
            return texts[action]
    if entry.entity_type == ActivityEntity.DEMO:
        texts = {
            "created": f"Створено демо-сайт «{_short(new)}»",
            "deleted": f"Видалено демо-сайт «{_short(old)}»",
            "moved": f"Демо-сайт «{_short(new)}» перенесено з об'єднаного дубліката",
            "shared": f"Створено посилання для клієнта на демо «{_short(new)}»",
            "link_rotated": f"Створено нове посилання для клієнта на демо «{_short(new)}»",
            "unshared": f"Вимкнено посилання для клієнта на демо «{_short(new)}»",
            "exported": f"Демо-сайт «{_short(new)}» експортовано в ZIP",
            "published": f"Демо «{_short(new)}» опубліковано на публічному сервері",
            "republished": f"Публічну сторінку демо «{_short(new)}» оновлено",
            "unpublished": f"Демо «{_short(new)}» знято з публічного сервера",
            "feedback_accepted": f"Відгук клієнта на демо «{_short(new)}» прийнято",
        }
        if action in texts:
            return texts[action]
    if entry.entity_type == ActivityEntity.TAG:
        texts = {
            "added": f"Додано мітку «{_short(new)}»",
            "removed": (f"Мітку «{_short(old)}» видалено зі списку міток"
                        if entry.actor == "tag_deleted" else f"Знято мітку «{_short(old)}»"),
        }
        if action in texts:
            return texts[action]
    if entry.entity_type == ActivityEntity.SEQUENCE:
        texts = {
            "enrolled": f"Додано до послідовності «{_short(new)}»",
            "step_done": f"Крок послідовності виконано: {_short(new, 160)}",
            "step_skipped": f"Крок послідовності пропущено: {_short(new, 160)}",
            "postponed": f"Крок послідовності перенесено: {_short(new, 160)}",
            "paused": f"Послідовність «{_short(new)}» на паузі",
            "resumed": f"Послідовність «{_short(new)}» продовжено",
            "stopped": f"Послідовність «{_short(new)}» зупинено: {_short(old)}",
            "completed": f"Послідовність «{_short(new)}» завершено",
        }
        if action in texts:
            return texts[action]
    if entry.entity_type == ActivityEntity.DEAL:
        texts = {
            "created": f"Створено угоду «{_short(new)}»",
            "stage": (f"Угода: етап «{DealStage.LABELS.get(old or '', _short(old))}» → "
                      f"«{DealStage.LABELS.get(new or '', _short(new))}»"),
            "deleted": f"Видалено угоду «{_short(old)}»",
        }
        if action in texts:
            return texts[action]
    if entry.entity_type == ActivityEntity.PROPOSAL:
        texts = {
            "created": f"Створено комерційну пропозицію {_short(new)}",
            "status": (f"Пропозиція {_short(entry.field, 40)}: "
                       f"«{ProposalStatus.LABELS.get(old or '', _short(old))}» → "
                       f"«{ProposalStatus.LABELS.get(new or '', _short(new))}»"),
            "deleted": f"Видалено комерційну пропозицію {_short(old)}",
            "follow_up": _follow_up(entry),
        }
        if action in texts:
            return texts[action]
    return f"{entry.entity_type}: {action}"


def _follow_up(entry: ActivityLog) -> str:
    """Stage 12.4: «Позначити надісланою» recorded the sending and / or a reminder."""
    parts = []
    if (entry.old_value or "").startswith("interaction:"):
        parts.append("надсилання записано в історію")
    new = entry.new_value or ""
    if new.startswith("reminder_kept:"):
        parts.append("нагадування вже було заплановано")
    elif new.startswith("reminder:"):
        parts.append("заплановано нагадування")
    return f"Пропозиція {_short(entry.field, 40)}: {', '.join(parts) or 'надіслано'}"


def activity_out(entry: ActivityLog, business_name: Optional[str] = None) -> ActivityOut:
    return ActivityOut(
        id=entry.id, business_id=entry.business_id, business_name=business_name,
        entity_type=entry.entity_type, entity_id=entry.entity_id, action=entry.action,
        field=entry.field, old_value=entry.old_value, new_value=entry.new_value,
        actor=entry.actor, created_at=as_utc(entry.created_at), summary=describe(entry),
    )


def business_activity(db: Session, business_id: int, *, field: Optional[str] = None,
                      limit: int = 100, offset: int = 0) -> list[ActivityOut]:
    statement = select(ActivityLog).where(ActivityLog.business_id == business_id)
    if field:
        statement = statement.where(ActivityLog.field == field)
    rows = db.scalars(statement.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
                      .limit(limit).offset(offset))
    return [activity_out(row) for row in rows]


def recent_activity(db: Session, *, limit: int = 15) -> list[ActivityOut]:
    """Latest actions across live leads (dashboard)."""
    live = Business.is_deleted.is_(False)
    if db.get_bind().dialect.name == "sqlite":
        # Stage 12.3: almost every lead is live; without the hint SQLite walks all the
        # leads through the is_deleted index instead of the newest log rows (100k: 0.1 s).
        live = func.likely(live)
    rows = db.execute(
        select(ActivityLog, Business.name)
        .join(Business, Business.id == ActivityLog.business_id)
        .where(live, Business.merged_into_id.is_(None))
        .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
        .limit(limit)
    ).all()
    return [activity_out(entry, name) for entry, name in rows]
