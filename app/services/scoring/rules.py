"""Scoring rules: weights, penalties, tier thresholds and niche values (app_settings).

The rules are stored under one app_settings key with a revision number that grows on
every save. A score row remembers the version "<ENGINE>:<revision>" it was made with;
ENGINE grows when the calculation itself changes in a new release, so every row is
recalculated after such an update.
"""
import logging
from typing import Optional

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import AppSetting
from app.models.mixins import utcnow
from app.schemas.scoring import ScoringRules, ScoringRulesIn

logger = logging.getLogger(__name__)

KEY = "lead_scoring"
ENGINE = 1

FACTOR_LABELS = {
    "website": "Потреба в сайті",
    "reachability": "Можна зв'язатися",
    "online": "Активність онлайн без сайту",
    "active": "Ознаки, що бізнес працює",
    "niche": "Цінність ніші",
    "response": "Реакція на контакт",
}
FACTOR_HELP = {
    "website": "Без сайту (вручну) — 100 %, сайт не знайдено — 90 %, сайт не працює — 80 %, "
               "невизначено — 40 % (20 %, якщо джерело вказує сайт), сайт є — 0. "
               "Не перевірено — «Невідомо».",
    "reachability": "Є телефон — 100 %, e-mail або Telegram — 60 %, лише інші соцмережі — "
                    "40 %. Контактів немає — «Невідомо».",
    "online": "Є соцмережі, а сайту немає — 100 %; є і соцмережі, і сайт — 0. "
              "Соцмереж немає — «Невідомо».",
    "active": "Графік роботи в OpenStreetMap або контакт, перевірений вручну, — 100 %. "
              "Інакше — «Невідомо».",
    "niche": "Цінність категорії для твоїх послуг (нижче): висока — 100 %, середня — 60 %, "
             "низька — 25 %. Не задано — «Невідомо».",
    "response": "Відповідь клієнта, домовленість, зустріч, переговори або статус "
                "«Зацікавлений» / «Переговори» — 100 %; контакт був без відповіді — 0. "
                "Ще не контактували — «Невідомо».",
}
PENALTY_LABELS = {
    "closed": "Ознаки закриття",
    "rejected": "Відмова (статус «Відхилено»)",
}
PENALTY_HELP = {
    "closed": "Теги OpenStreetMap disused: / abandoned: / was: / demolished: / removed:, "
              "графік «closed» / «off» або shop=vacant.",
    "rejected": "CRM-статус «Відхилено».",
}
NICHE_LABELS = {"HIGH": "Висока", "MEDIUM": "Середня", "LOW": "Низька"}


def defaults() -> ScoringRules:
    rules = ScoringRules()
    rules.version = version_of(rules.revision)
    return rules


def version_of(revision: int) -> str:
    return f"{ENGINE}:{revision}"


def load_rules(db: Session) -> ScoringRules:
    """Stored rules; defaults when nothing is stored, the value is invalid or the
    database is not ready (the app never fails because of them)."""
    try:
        row = db.get(AppSetting, KEY)
    except SQLAlchemyError:
        db.rollback()
        return defaults()
    if row is None or not isinstance(row.value, dict):
        return defaults()
    try:
        rules = ScoringRules.model_validate(row.value)
    except ValidationError:
        logger.warning("Stored lead scoring rules are invalid, using defaults")
        rules = ScoringRules(revision=int(row.value.get("revision") or 0)
                             if isinstance(row.value.get("revision"), int) else 0)
    rules.version = version_of(rules.revision)
    return rules


def save_rules(db: Session, data: ScoringRulesIn) -> ScoringRules:
    """Save new rules (a new revision: every score is recalculated)."""
    row = db.get(AppSetting, KEY)
    current = load_rules(db)
    rules = ScoringRules(**data.model_dump(), revision=current.revision + 1,
                         updated_at=utcnow())
    rules.version = version_of(rules.revision)
    payload = rules.model_dump(mode="json", exclude={"version"})
    if row is None:
        db.add(AppSetting(key=KEY, value=payload))
    else:
        row.value = payload
    db.commit()
    return rules


def reset_rules(db: Session) -> ScoringRules:
    """Default weights, penalties and thresholds; the niche values are kept."""
    current = load_rules(db)
    return save_rules(db, ScoringRulesIn(niche_values=current.niche_values))


def niche_value(rules: ScoringRules, category_id: Optional[int]) -> Optional[str]:
    if not category_id:
        return None
    return rules.niche_values.get(str(category_id))
