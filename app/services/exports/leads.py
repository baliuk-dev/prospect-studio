"""Lead base export to .xlsx (PLAN.md stage 8).

Modes: every lead, the selected leads, or every lead matching the lead list's filters
(all results, not one page). Ids are read once in the list's sort order, then the data
is loaded and written in chunks of CHUNK leads (a few IN (...) queries per chunk, no
N+1), so memory does not grow with the base.

Sheets (ARCHITECTURE.md §8 + the CRM data of stage 7): Ліди (one row per lead), Без
сайту (вручну), Сайт не знайдено, Потребують перевірки, Телефони (call list without
"do not contact" leads), Контакти, Взаємодії, Нагадування, Демо-сайти (stage 11.6: the
demos of the leads with their public page, app/services/exports/demos.py), Підсумок.

Read-only: the export never writes to the database.
"""
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationAppError
from app.models import (
    ActivityLog,
    Business,
    BusinessSource,
    BusinessTag,
    Category,
    Contact,
    Interaction,
    Reminder,
    Tag,
    WebsiteCheck,
)
from app.models.business import ContactType, ContactVerification
from app.models.crm import ActivityEntity, CrmStatus, InteractionKind, Priority
from app.models.mixins import utcnow
from app.models.scoring import ScoreTier
from app.models.verification import WebsiteStatus
from app.schemas.exports import (
    LEAD_COLUMNS,
    LEAD_SHEETS,
    ExportOption,
    ExportPreset,
    LeadExportOptions,
    LeadExportRequest,
)
from app.schemas.verification import MAX_BATCH_BUSINESSES
from app.services.crm.activity import CONTACT_LABELS
from app.services.crm.common import live_conditions
from app.services.crm.contacts import pick_main, sort_key
from app.services.crm.leads import LeadFilters, conditions_for, order_by_sort
from app.services.exports import demos as demo_sheet
from app.services.exports.xlsx import Book, Column
from app.services.reports.describe import describe_filters
from app.services.reports.period import Period, to_local, zone_label
from app.services.reports.service import share
from app.services.scoring import service as scoring
from app.services.scoring.rules import load_rules
from app.workers.timeutil import as_utc

CHUNK = 500
NOTES_SEPARATOR = " | "
SOURCE_LABELS = {"osm": "OpenStreetMap", "website": "Сайт бізнесу", "manual": "Вручну"}
MODE_LABELS = {"all": "Усі ліди", "selected": "Вибрані ліди", "filtered": "Ліди за фільтрами"}

SHEET_TITLES = {
    "leads": "Ліди",
    "no_website": "Без сайту (вручну)",
    "not_found": "Сайт не знайдено",
    "needs_check": "Потребують перевірки",
    "phones": "Телефони",
    "contacts": "Контакти",
    "interactions": "Взаємодії",
    "reminders": "Нагадування",
    "demos": "Демо-сайти",
    "summary": "Підсумок",
}
SHEET_HINTS = {
    "leads": "Один рядок — один бізнес, усі вибрані колонки",
    "no_website": "Відсутність сайту підтверджена вручну",
    "not_found": "Автоматична перевірка не знайшла сайт",
    "needs_check": "Невизначений результат перевірки (UNCERTAIN)",
    "phones": "Список для дзвінків: ліди з телефоном, крім «Не контактувати»",
    "contacts": "Один рядок — один контакт (без видалених)",
    "interactions": "Журнал взаємодій",
    "reminders": "Заплановані й виконані дії",
    "demos": "Демо лідів: публічна сторінка, перегляди й відгуки",
    "summary": "Параметри експорту й статистика",
}
# Statuses whose check names the business's own site (selected_url).
SITE_STATUSES = (WebsiteStatus.WEBSITE_FOUND, WebsiteStatus.WEBSITE_BROKEN)
# Status sheets: website_status of the leads they list.
STATUS_SHEETS = {
    "no_website": WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE,
    "not_found": WebsiteStatus.WEBSITE_NOT_FOUND,
    "needs_check": WebsiteStatus.UNCERTAIN,
}

CRM_FILLS = {
    CrmStatus.NEW: "gray", CrmStatus.TO_CONTACT: "blue", CrmStatus.CONTACTED: "teal",
    CrmStatus.INTERESTED: "green", CrmStatus.NEGOTIATION: "amber", CrmStatus.CLIENT: "green",
    CrmStatus.REJECTED: "gray", CrmStatus.DO_NOT_CONTACT: "red",
}
PRIORITY_FILLS = {Priority.URGENT: "red", Priority.HIGH: "amber", Priority.LOW: "gray"}
WEBSITE_FILLS = {
    WebsiteStatus.WEBSITE_FOUND: "green", WebsiteStatus.WEBSITE_NOT_FOUND: "gray",
    WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE: "gray", WebsiteStatus.UNCERTAIN: "amber",
    WebsiteStatus.WEBSITE_BROKEN: "red",
}


@dataclass(frozen=True)
class LeadColumn:
    key: str
    label: str
    columns: tuple[Column, ...]
    default: bool = True
    required: bool = False


COLUMNS: tuple[LeadColumn, ...] = (
    LeadColumn("id", "ID", (Column("ID", 8, "int"),), required=True),
    LeadColumn("name", "Назва бізнесу", (Column("Назва бізнесу", 34),), required=True),
    LeadColumn("category", "Категорія", (Column("Категорія", 20),)),
    LeadColumn("city", "Місто", (Column("Місто", 18),)),
    LeadColumn("region", "Область", (Column("Область", 22),)),
    LeadColumn("address", "Адреса", (Column("Адреса", 38),)),
    LeadColumn("coordinates", "Координати (широта, довгота)",
               (Column("Широта", 11, "coord"), Column("Довгота", 11, "coord"))),
    LeadColumn("phone", "Телефон", (Column("Телефон", 18),)),
    LeadColumn("email", "Email", (Column("Email", 28),)),
    LeadColumn("main_contact", "Основний контакт", (Column("Основний контакт", 32),)),
    LeadColumn("main_contact_type", "Тип основного контакту",
               (Column("Тип основного контакту", 16),)),
    LeadColumn("other_contacts", "Додаткові контакти", (Column("Додаткові контакти", 48),)),
    LeadColumn("website", "Вебсайт", (Column("Вебсайт", 32, "url"),)),
    LeadColumn("website_status", "Статус сайту", (Column("Статус сайту", 20),)),
    LeadColumn("website_confidence", "Впевненість перевірки",
               (Column("Впевненість перевірки", 13, "percent"),)),
    LeadColumn("website_checked_at", "Остання перевірка сайту",
               (Column("Остання перевірка сайту", 18, "datetime"),)),
    LeadColumn("crm_status", "CRM-статус", (Column("CRM-статус", 16),)),
    LeadColumn("priority", "Пріоритет", (Column("Пріоритет", 13),)),
    # Stage 11.1: the score as the card explains it now (calculated during the export).
    LeadColumn("score", "Оцінка ліда (бал і група)",
               (Column("Бал", 8, "int"), Column("Група оцінки", 14))),
    LeadColumn("tags", "Мітки", (Column("Мітки", 28),)),
    LeadColumn("created_at", "Дата створення", (Column("Дата створення", 17, "datetime"),)),
    LeadColumn("updated_at", "Останнє оновлення",
               (Column("Останнє оновлення", 17, "datetime"),)),
    LeadColumn("last_interaction_at", "Дата останньої взаємодії",
               (Column("Остання взаємодія", 17, "datetime"),)),
    LeadColumn("next_action", "Наступна запланована дія", (Column("Наступна дія", 34),)),
    LeadColumn("next_action_at", "Дата наступної дії",
               (Column("Дата наступної дії", 17, "datetime"),)),
    LeadColumn("notes", "Нотатки", (Column("Нотатки", 50),)),
    LeadColumn("sources", "Джерела", (Column("Джерела", 28),)),
    LeadColumn("source_url", "Посилання на джерело", (Column("Посилання на джерело", 40, "url"),)),
)
COLUMN_BY_KEY = {column.key: column for column in COLUMNS}
assert tuple(COLUMN_BY_KEY) == LEAD_COLUMNS

STATUS_SHEET_COLUMNS = ("id", "name", "category", "city", "region", "address", "phone",
                        "email", "main_contact", "website", "website_status",
                        "website_confidence", "website_checked_at", "crm_status", "priority")


# Stage 12.3: ready choices. «Лише ліди» is the dialog's default above BIG_EXPORT leads:
# one row per lead with its main data, several times faster than the full report.
BIG_EXPORT = 20000
LEADS_PRESET_SHEETS = ("leads", "summary")
LEADS_PRESET_COLUMNS = ("id", "name", "category", "city", "region", "address", "phone", "email",
                        "main_contact", "main_contact_type", "other_contacts", "website",
                        "website_status", "crm_status", "priority", "score")
PRESETS = (
    ExportPreset(key="leads", label="Лише ліди",
                 hint="Аркуш «Ліди»: основні дані, контакти, CRM-статус, пріоритет, оцінка, "
                      "статус сайту + короткий підсумок. Найшвидше для великої бази.",
                 sheets=list(LEADS_PRESET_SHEETS), columns=list(LEADS_PRESET_COLUMNS)),
    ExportPreset(key="full", label="Повний звіт",
                 hint="Усі аркуші (контакти, взаємодії, нагадування, демо…) й усі колонки.",
                 sheets=list(LEAD_SHEETS), columns=[c.key for c in COLUMNS]),
)


def export_options() -> LeadExportOptions:
    return LeadExportOptions(
        sheets=[ExportOption(key=key, label=SHEET_TITLES[key], hint=SHEET_HINTS[key])
                for key in LEAD_SHEETS],
        columns=[ExportOption(key=c.key, label=c.label, default=c.default, required=c.required)
                 for c in COLUMNS],
        max_leads=get_settings().export_max_leads,
        max_selected=MAX_BATCH_BUSINESSES,
        presets=list(PRESETS), big_export=BIG_EXPORT, big_preset="leads",
    )


# ---------- data ----------

LEAD_FIELDS = (Business.id, Business.name, Business.category_id, Business.city_name,
               Business.region_name, Business.address, Business.lat, Business.lon,
               Business.website_url, Business.website_status, Business.website_confidence,
               Business.website_checked_at, Business.crm_status, Business.priority,
               Business.created_at, Business.updated_at)
CONTACT_FIELDS = (Contact.id, Contact.business_id, Contact.type, Contact.value_raw,
                  Contact.value_normalized, Contact.source, Contact.source_url,
                  Contact.obtained_at, Contact.verification_status, Contact.is_primary,
                  Contact.deleted_at)
INTERACTION_FIELDS = (Interaction.id, Interaction.business_id, Interaction.kind,
                      Interaction.text, Interaction.occurred_at, Interaction.created_at)
REMINDER_FIELDS = (Reminder.id, Reminder.business_id, Reminder.text, Reminder.due_at,
                   Reminder.is_done, Reminder.done_at, Reminder.created_at)
CONTACT_KEYS = {"phone", "email", "main_contact", "main_contact_type", "other_contacts"}


@dataclass(frozen=True)
class Needs:
    """What the chosen sheets and columns need (stage 12.3): only that is loaded."""

    contacts: bool = True          # live contacts (contact columns, Телефони, Контакти)
    interactions: bool = True      # every interaction (Нотатки, Взаємодії)
    last_interaction: bool = True  # only the latest date
    reminders: bool = True         # every reminder (Нагадування)
    next_reminder: bool = True     # only the open ones (Наступна дія)
    sources: bool = True
    site: bool = True
    scores: bool = True
    tags: bool = True
    counts: bool = True            # the summary's counters

    @classmethod
    def of(cls, sheets: list[str], keys: set[str]) -> "Needs":
        return cls(
            contacts=bool(keys & CONTACT_KEYS) or "phones" in sheets or "contacts" in sheets,
            interactions="notes" in keys or "interactions" in sheets,
            last_interaction="last_interaction_at" in keys or "phones" in sheets,
            reminders="reminders" in sheets,
            next_reminder=bool(keys & {"next_action", "next_action_at"}) or "phones" in sheets,
            sources=bool(keys & {"sources", "source_url"}),
            site="website" in keys,
            scores="score" in keys,
            tags="tags" in keys,
            counts="summary" in sheets,
        )


@dataclass
class LeadData:
    business: Any  # a row of LEAD_FIELDS (attribute access as on Business)
    category: Optional[str]
    contacts: list = field(default_factory=list)       # live, main order
    interactions: list = field(default_factory=list)   # newest first
    reminders: list = field(default_factory=list)      # by due date (only open ones
    #                                                    when the sheet is not exported)
    sources: list[tuple] = field(default_factory=list)            # (source, source_id, url)
    closed_dnc: set[int] = field(default_factory=set)             # reminder ids
    verified_site: Optional[str] = None  # the URL of the check that set the current status
    score: Optional[tuple[int, str]] = None  # (score, tier), stage 11.1
    tags: list[str] = field(default_factory=list)
    # counters of the summary (also when the rows themselves are not loaded)
    contact_count: int = 0
    interaction_count: int = 0
    last_interaction_at: Optional[datetime] = None
    reminders_open: int = 0
    reminders_done: int = 0

    @property
    def website(self) -> Optional[str]:
        return self.verified_site or self.business.website_url

    @property
    def main(self):
        return pick_main(self.contacts)

    def primary(self, kind: str):
        of_kind = [c for c in self.contacts if c.type == kind]
        primary = [c for c in of_kind if c.is_primary]
        return (primary or of_kind or [None])[0]

    @property
    def next_reminder(self):
        return next((r for r in self.reminders if not r.is_done), None)


def _load(db: Session, ids: list[int], categories: dict[int, str], needs: Needs = Needs(),
          rules=None) -> list[LeadData]:
    """The chunk's leads with what `needs` asks for: a few IN (...) queries of plain
    columns (no ORM objects to build and track)."""
    data = {row.id: LeadData(business=row, category=categories.get(row.category_id))
            for row in db.execute(select(*LEAD_FIELDS).where(Business.id.in_(ids)))}
    if not data:
        return []
    if needs.contacts:
        for contact in db.execute(select(*CONTACT_FIELDS).where(
                Contact.business_id.in_(ids), Contact.deleted_at.is_(None))):
            data[contact.business_id].contacts.append(contact)
        for item in data.values():
            item.contacts.sort(key=sort_key)
            item.contact_count = len(item.contacts)
    elif needs.counts:
        for business_id, count in db.execute(
                select(Contact.business_id, func.count()).where(
                    Contact.business_id.in_(ids), Contact.deleted_at.is_(None))
                .group_by(Contact.business_id)):
            data[business_id].contact_count = count
    if needs.interactions:
        for row in db.execute(select(*INTERACTION_FIELDS).where(
                Interaction.business_id.in_(ids))
                .order_by(Interaction.occurred_at.desc(), Interaction.id.desc())):
            data[row.business_id].interactions.append(row)
        for item in data.values():
            item.interaction_count = len(item.interactions)
            if item.interactions:
                item.last_interaction_at = item.interactions[0].occurred_at
    elif needs.last_interaction or needs.counts:
        for business_id, count, last in db.execute(
                select(Interaction.business_id, func.count(),
                       func.max(Interaction.occurred_at))
                .where(Interaction.business_id.in_(ids)).group_by(Interaction.business_id)):
            item = data[business_id]
            item.interaction_count = count
            item.last_interaction_at = _as_datetime(last)
    if needs.reminders or needs.next_reminder:
        query = select(*REMINDER_FIELDS).where(Reminder.business_id.in_(ids))
        if not needs.reminders:
            query = query.where(Reminder.is_done.is_(False))
        for row in db.execute(query.order_by(Reminder.due_at, Reminder.id)):
            data[row.business_id].reminders.append(row)
    if needs.reminders:
        for item in data.values():
            item.reminders_done = sum(1 for r in item.reminders if r.is_done)
            item.reminders_open = len(item.reminders) - item.reminders_done
    elif needs.counts:
        for business_id, done, count in db.execute(
                select(Reminder.business_id, Reminder.is_done, func.count())
                .where(Reminder.business_id.in_(ids))
                .group_by(Reminder.business_id, Reminder.is_done)):
            item = data[business_id]
            if done:
                item.reminders_done = count
            else:
                item.reminders_open = count
    if needs.sources:
        for business_id, source, source_id, url in db.execute(
                select(BusinessSource.business_id, BusinessSource.source,
                       BusinessSource.source_id, BusinessSource.source_url)
                .where(BusinessSource.business_id.in_(ids)).order_by(BusinessSource.id)):
            data[business_id].sources.append((source, source_id, url))
    if needs.site:
        # The site found by Website Verification (or given by a person): the URL of the
        # latest check that produced the current status "found" / "broken".
        for business_id, url in db.execute(
                select(WebsiteCheck.business_id, WebsiteCheck.selected_url)
                .join(Business, Business.id == WebsiteCheck.business_id)
                .where(WebsiteCheck.business_id.in_(ids), WebsiteCheck.selected_url.is_not(None),
                       WebsiteCheck.status == Business.website_status,
                       Business.website_status.in_(SITE_STATUSES))
                .order_by(WebsiteCheck.business_id, WebsiteCheck.finished_at, WebsiteCheck.id)):
            data[business_id].verified_site = url  # the latest one wins
    if needs.reminders:
        reminder_ids = [r.id for item in data.values() for r in item.reminders]
        if reminder_ids:
            closed = set(db.scalars(select(ActivityLog.entity_id).where(
                ActivityLog.entity_type == ActivityEntity.REMINDER,
                ActivityLog.action == "closed_dnc", ActivityLog.entity_id.in_(reminder_ids))))
            for item in data.values():
                item.closed_dnc = {r.id for r in item.reminders if r.id in closed}
    if (needs.scores or needs.tags) and scoring.ready(db):  # stage 11.1 tables (0008)
        if needs.scores:
            # Stage 12.3: fresh stored scores as they are, only stale ones calculated.
            for business_id, score in scoring.current_scores(db, list(data), rules).items():
                data[business_id].score = score
        if needs.tags:
            for business_id, name in db.execute(
                    select(BusinessTag.business_id, Tag.name)
                    .join(Tag, Tag.id == BusinessTag.tag_id)
                    .where(BusinessTag.business_id.in_(ids)).order_by(Tag.name_normalized)):
                data[business_id].tags.append(name)
    return [data[bid] for bid in ids if bid in data]


def _as_datetime(value) -> Optional[datetime]:
    """max() over a DateTime column comes back as SQLite text."""
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


# ---------- values ----------

def _contact_text(contact: Contact) -> str:
    return f"{CONTACT_LABELS.get(contact.type, contact.type)}: {contact.value_normalized}"


def _source_text(sources: list[tuple]) -> Optional[str]:
    parts = []
    for source, source_id, _ in sources:
        label = SOURCE_LABELS.get(source, source)
        parts.append(f"{label} ({source_id})" if source_id and source != "manual" else label)
    return "; ".join(dict.fromkeys(parts)) or None


class Writer:
    """Turns LeadData into rows of the selected sheets, keeping the summary counters."""

    def __init__(self, book: Book, request: LeadExportRequest, tz_offset: int) -> None:
        self.book = book
        self.tz_offset = tz_offset
        self._shift = timedelta(minutes=tz_offset)
        self.sheets = request.sheets or list(LEAD_SHEETS)
        chosen = set(request.columns or [c.key for c in COLUMNS if c.default])
        self.lead_columns = [c for c in COLUMNS if c.required or c.key in chosen]
        self.status_columns = [COLUMN_BY_KEY[k] for k in STATUS_SHEET_COLUMNS]
        keys: set[str] = set()
        if "leads" in self.sheets:
            keys |= {c.key for c in self.lead_columns}
        if any(key in self.sheets for key in STATUS_SHEETS):
            keys |= set(STATUS_SHEET_COLUMNS)
        self.keys = keys  # the lead values the chosen sheets show
        self.needs = Needs.of(self.sheets, keys)
        self.counters = {"leads": 0, "contacts": 0, "interactions": 0, "reminders": 0,
                         "reminders_open": 0, "reminders_done": 0, "phones": 0}
        self.by_status: Counter = Counter()
        self.by_priority: Counter = Counter()
        self.by_website: Counter = Counter()
        self.out: dict = {}
        if "leads" in self.sheets:
            self.out["leads"] = book.sheet(SHEET_TITLES["leads"], self._flat(self.lead_columns))
        for key in STATUS_SHEETS:
            if key in self.sheets:
                self.out[key] = book.sheet(SHEET_TITLES[key], self._flat(
                    [COLUMN_BY_KEY[k] for k in STATUS_SHEET_COLUMNS]))
        if "phones" in self.sheets:
            self.out["phones"] = book.sheet(SHEET_TITLES["phones"], [
                Column("ID", 8, "int"), Column("Назва бізнесу", 34), Column("Категорія", 20),
                Column("Місто", 18), Column("Адреса", 36), Column("Основний телефон", 18),
                Column("Інші телефони", 30), Column("Телефон перевірено", 12),
                Column("CRM-статус", 16), Column("Пріоритет", 13), Column("Статус сайту", 20),
                Column("Остання взаємодія", 17, "datetime"), Column("Наступна дія", 34),
                Column("Дата наступної дії", 17, "datetime"),
            ])
        if "contacts" in self.sheets:
            self.out["contacts"] = book.sheet(SHEET_TITLES["contacts"], [
                Column("ID бізнесу", 10, "int"), Column("Назва бізнесу", 34),
                Column("Тип контакту", 14), Column("Значення", 32),
                Column("Нормалізоване значення", 32), Column("Джерело", 16),
                Column("URL джерела", 40, "url"), Column("Основний", 10),
                Column("Перевірений", 11), Column("Дата додавання", 17, "datetime"),
            ])
        if "interactions" in self.sheets:
            self.out["interactions"] = book.sheet(SHEET_TITLES["interactions"], [
                Column("ID бізнесу", 10, "int"), Column("Назва бізнесу", 34),
                Column("Тип взаємодії", 22), Column("Текст", 70),
                Column("Дата", 17, "datetime"), Column("Записано", 17, "datetime"),
            ])
        if "reminders" in self.sheets:
            self.out["reminders"] = book.sheet(SHEET_TITLES["reminders"], [
                Column("ID бізнесу", 10, "int"), Column("Назва бізнесу", 34),
                Column("Опис", 50), Column("Дата і час", 17, "datetime"),
                Column("Статус", 26), Column("Виконано", 17, "datetime"),
                Column("Створено", 17, "datetime"),
            ])
        self.demos: Optional[demo_sheet.DemoContext] = None
        if "demos" in self.sheets:
            self.out["demos"] = book.sheet(SHEET_TITLES["demos"], demo_sheet.COLUMNS)

    @staticmethod
    def _flat(columns: list[LeadColumn]) -> list[Column]:
        return [c for column in columns for c in column.columns]

    def local(self, value: Optional[datetime]) -> Optional[datetime]:
        if not value:
            return None
        if value.tzinfo is None:  # stored UTC (SQLite): the same as to_local, faster
            return value - self._shift
        return to_local(value, self.tz_offset)

    # ----- one lead -----
    @staticmethod
    def _score(item: LeadData) -> list:
        if item.score is None:
            return [None, None]
        score, tier = item.score
        if tier == ScoreTier.EXCLUDED:
            return [None, ScoreTier.LABELS[tier]]
        return [score, ScoreTier.LABELS.get(tier, tier)]

    def _value_map(self, item: LeadData) -> dict[str, list]:
        """The values of the lead columns the chosen sheets show (once per lead)."""
        b = item.business
        keys = self.keys
        local = self.local
        values: dict[str, list] = {
            "id": [b.id], "name": [b.name], "category": [item.category],
            "city": [b.city_name], "region": [b.region_name], "address": [b.address],
            "crm_status": [CrmStatus.LABELS.get(b.crm_status, b.crm_status)],
            "priority": [Priority.LABELS.get(b.priority, b.priority)],
        }
        if "coordinates" in keys:
            values["coordinates"] = [b.lat, b.lon]
        if keys & CONTACT_KEYS:
            main = item.main
            phone = item.primary(ContactType.PHONE)
            email = item.primary(ContactType.EMAIL)
            shown = {c.id for c in (main, phone, email) if c is not None}
            values["phone"] = [phone.value_normalized if phone else None]
            values["email"] = [email.value_normalized if email else None]
            values["main_contact"] = [main.value_normalized if main else None]
            values["main_contact_type"] = [CONTACT_LABELS.get(main.type, main.type)
                                           if main else None]
            if "other_contacts" in keys:
                values["other_contacts"] = ["; ".join(
                    _contact_text(c) for c in item.contacts if c.id not in shown) or None]
        if "website" in keys:
            values["website"] = [item.website]
        values["website_status"] = [WebsiteStatus.LABELS.get(b.website_status, b.website_status)
                                    if b.website_status else WebsiteStatus.UNCHECKED_LABEL]
        if "website_confidence" in keys:
            values["website_confidence"] = [b.website_confidence]
        if "website_checked_at" in keys:
            values["website_checked_at"] = [local(b.website_checked_at)]
        if "score" in keys:
            values["score"] = self._score(item)
        if "tags" in keys:
            values["tags"] = [", ".join(item.tags) or None]
        if "created_at" in keys:
            values["created_at"] = [local(b.created_at)]
        if "updated_at" in keys:
            values["updated_at"] = [local(b.updated_at)]
        if "last_interaction_at" in keys:
            values["last_interaction_at"] = [local(item.last_interaction_at)]
        if keys & {"next_action", "next_action_at"}:
            nxt = item.next_reminder
            values["next_action"] = [nxt.text if nxt else None]
            values["next_action_at"] = [local(nxt.due_at) if nxt else None]
        if "notes" in keys:
            notes = [f"{local(n.occurred_at):%d.%m.%Y}: {n.text}"
                     for n in item.interactions if n.kind == InteractionKind.NOTE]
            values["notes"] = [NOTES_SEPARATOR.join(notes) or None]
        if "sources" in keys:
            values["sources"] = [_source_text(item.sources)]
        if "source_url" in keys:
            values["source_url"] = [next((url for _, _, url in item.sources if url), None)]
        return values

    @staticmethod
    def _row(item: LeadData, values: dict[str, list],
             columns: list[LeadColumn]) -> tuple[list, dict]:
        b = item.business
        row: list = []
        fills: dict[int, str] = {}
        for column in columns:
            if column.key == "crm_status" and b.crm_status in CRM_FILLS:
                fills[len(row)] = CRM_FILLS[b.crm_status]
            elif column.key == "priority" and b.priority in PRIORITY_FILLS:
                fills[len(row)] = PRIORITY_FILLS[b.priority]
            elif column.key == "website_status" and b.website_status in WEBSITE_FILLS:
                fills[len(row)] = WEBSITE_FILLS[b.website_status]
            row.extend(values[column.key])
        return row, fills

    def _values(self, item: LeadData, columns: list[LeadColumn]) -> tuple[list, dict]:
        return self._row(item, self._value_map(item), columns)

    def write(self, item: LeadData) -> None:
        b = item.business
        self.counters["leads"] += 1
        self.by_status[b.crm_status] += 1
        self.by_priority[b.priority] += 1
        self.by_website[b.website_status] += 1
        self.counters["contacts"] += item.contact_count
        self.counters["interactions"] += item.interaction_count
        self.counters["reminders"] += item.reminders_open + item.reminders_done
        self.counters["reminders_open"] += item.reminders_open
        self.counters["reminders_done"] += item.reminders_done

        values = None
        if "leads" in self.out:
            values = self._value_map(item)
            self.out["leads"].append(*self._row(item, values, self.lead_columns))
        for key, status in STATUS_SHEETS.items():
            if key in self.out and b.website_status == status:
                values = values or self._value_map(item)
                self.out[key].append(*self._row(item, values, self.status_columns))
        phones = [c for c in item.contacts if c.type == ContactType.PHONE] \
            if "phones" in self.out else []
        if phones and b.crm_status != CrmStatus.DO_NOT_CONTACT:
            main_phone = item.primary(ContactType.PHONE)
            nxt = item.next_reminder
            self.counters["phones"] += 1
            self.out["phones"].append([
                b.id, b.name, item.category, b.city_name, b.address,
                main_phone.value_normalized,
                "; ".join(c.value_normalized for c in phones if c.id != main_phone.id) or None,
                "Так" if main_phone.verification_status == ContactVerification.VERIFIED
                else "Ні",
                CrmStatus.LABELS.get(b.crm_status, b.crm_status),
                Priority.LABELS.get(b.priority, b.priority),
                WebsiteStatus.LABELS.get(b.website_status, WebsiteStatus.UNCHECKED_LABEL)
                if b.website_status else WebsiteStatus.UNCHECKED_LABEL,
                self.local(item.last_interaction_at),
                nxt.text if nxt else None, self.local(nxt.due_at) if nxt else None,
            ], {8: CRM_FILLS.get(b.crm_status), 9: PRIORITY_FILLS.get(b.priority)})
        if "contacts" in self.out:
            for c in item.contacts:
                self.out["contacts"].append([
                    b.id, b.name, CONTACT_LABELS.get(c.type, c.type), c.value_raw,
                    c.value_normalized, SOURCE_LABELS.get(c.source, c.source), c.source_url,
                    "Так" if c.is_primary else "Ні",
                    "Так" if c.verification_status == ContactVerification.VERIFIED else "Ні",
                    self.local(c.obtained_at),
                ])
        if "interactions" in self.out:
            for row in item.interactions:
                self.out["interactions"].append([
                    b.id, b.name, InteractionKind.LABELS.get(row.kind, row.kind), row.text,
                    self.local(row.occurred_at), self.local(row.created_at),
                ])
        if "demos" in self.out and self.demos is not None:
            for row in self.demos.by_business.get(b.id, []):
                self.demos.rows += 1
                self.out["demos"].append(demo_sheet.values(b.id, b.name, row, self.local,
                                                           self.demos.publishing))
        if "reminders" in self.out:
            now = utcnow()
            for row in item.reminders:
                if row.is_done:
                    state = "Закрито («Не контактувати»)" if row.id in item.closed_dnc \
                        else "Виконано"
                else:
                    state = "Прострочено" if as_utc(row.due_at) < now else "Заплановано"
                self.out["reminders"].append([
                    b.id, b.name, row.text, self.local(row.due_at), state,
                    self.local(row.done_at), self.local(row.created_at),
                ])

    # ----- summary -----
    def summary(self, *, mode: str, filters: list[tuple[str, str]], requested: int,
                generated: datetime) -> None:
        if "summary" not in self.sheets:
            return
        sheet = self.book.key_value(SHEET_TITLES["summary"])
        total = self.counters["leads"]
        sheet.title("PROSPECT STUDIO — експорт лідів")
        sheet.section("Параметри", "Значення")
        sheet.row("Сформовано", self.local(generated), kinds=("text", "datetime"))
        sheet.row("Часовий пояс", zone_label(self.tz_offset))
        sheet.row("Режим", MODE_LABELS[mode])
        if mode == "selected":
            sheet.row("Вибрано лідів", requested, kinds=("text", "int"))
            sheet.row("Не знайдено або об'єднано з іншими", requested - total,
                      kinds=("text", "int"))
        if mode == "filtered":
            for label, value in filters or [("Фільтри", "не задано")]:
                sheet.row(f"Фільтр: {label}", value)
        sheet.row("Аркуші", ", ".join(SHEET_TITLES[key] for key in self.sheets))
        sheet.section("Експортовано", "Кількість")
        sheet.row("Бізнесів", total, kinds=("text", "int"))
        sheet.row("Контактів", self.counters["contacts"], kinds=("text", "int"))
        sheet.row("Взаємодій", self.counters["interactions"], kinds=("text", "int"))
        sheet.row("Нагадувань", self.counters["reminders"], kinds=("text", "int"))
        sheet.row("  з них активних", self.counters["reminders_open"], kinds=("text", "int"))
        sheet.row("  з них закритих", self.counters["reminders_done"], kinds=("text", "int"))
        if "phones" in self.out:
            sheet.row("Лідів у списку «Телефони»", self.counters["phones"],
                      kinds=("text", "int"))
        if "demos" in self.out and self.demos is not None:
            sheet.row("Демо-сайтів", self.demos.rows, kinds=("text", "int"))
        sheet.section("CRM-статус", "Бізнесів", "Частка")
        for status in CrmStatus.ALL:
            count = self.by_status.get(status, 0)
            sheet.row(CrmStatus.LABELS[status], count, share(count, total),
                      kinds=("text", "int", "percent"))
        sheet.section("Пріоритет", "Бізнесів", "Частка")
        for priority in reversed(Priority.ALL):
            count = self.by_priority.get(priority, 0)
            sheet.row(Priority.LABELS[priority], count, share(count, total),
                      kinds=("text", "int", "percent"))
        sheet.section("Статус сайту", "Бізнесів", "Частка")
        for status in (*WebsiteStatus.ALL, None):
            count = self.by_website.get(status, 0)
            label = WebsiteStatus.LABELS[status] if status else WebsiteStatus.UNCHECKED_LABEL
            sheet.row(label, count, share(count, total), kinds=("text", "int", "percent"))
        sheet.section("Примітки")
        for note in (
            "Об'єднані дублікати й видалені записи не експортуються; видалені контакти теж.",
            "Телефони збережено як текст у форматі E.164 (+380…).",
            "Аркуш «Телефони» не містить лідів зі статусом «Не контактувати».",
            "Дати й час — місцеві (часовий пояс вище).",
            "Автор взаємодій не зберігається (застосунок для одного користувача).",
            "Аркуш «Демо-сайти» — демо лідів з експорту; самі сайти вивантажуються "
            "в Demo Studio (ZIP). Перегляди публічних сторінок — орієнтовні, відгуки — без спаму.",
        ):
            sheet.row(note)


# ---------- the export ----------

@dataclass
class LeadExport:
    leads: int
    mode: str


def _conditions(request: LeadExportRequest, filters: LeadFilters) -> list:
    if request.mode == "selected":
        return [*live_conditions(), Business.id.in_(request.business_ids)]
    if request.mode == "filtered":
        return conditions_for(filters)
    return live_conditions()


def check_size(db: Session, request: LeadExportRequest, filters: LeadFilters) -> int:
    """How many leads the export will have; ValidationAppError above EXPORT_MAX_LEADS."""
    limit = get_settings().export_max_leads
    total = db.scalar(select(func.count(Business.id)).where(
        *_conditions(request, filters))) or 0
    if total > limit:
        raise ValidationAppError(
            f"Забагато лідів для одного файла: {total} (максимум {limit}). Звузь фільтри "
            "або збільш EXPORT_MAX_LEADS у .env.", code="export_too_large")
    return total


def lead_ids(db: Session, request: LeadExportRequest, filters: LeadFilters, *,
             sort: str, direction: str) -> list[int]:
    check_size(db, request, filters)
    return list(db.scalars(order_by_sort(
        select(Business.id).where(*_conditions(request, filters)), sort, direction)))


def apply_period(filters: LeadFilters, period: Optional[Period]) -> LeadFilters:
    """The report period (lead creation date) as lead filters (mode "filtered")."""
    if period is None or period.is_all:
        return filters
    return replace(filters, created_from=period.start, created_to=period.end)


# progress(phase, done, total): called between chunks; may raise to stop the export.
Progress = Callable[[str, int, int], None]


def fill_workbook(db: Session, book: Book, request: LeadExportRequest, filters: LeadFilters,
                  ids: list[int], *, tz_offset: int, generated: datetime,
                  period: Optional[Period] = None,
                  progress: Optional[Progress] = None) -> LeadExport:
    categories = dict(db.execute(select(Category.id, Category.name_uk)).all())
    writer = Writer(book, request, tz_offset)
    rules = load_rules(db) if writer.needs.scores and scoring.ready(db) else None
    if "demos" in writer.out:
        writer.demos = demo_sheet.context(db)
    total = len(ids)
    for start in range(0, total, CHUNK):
        if progress is not None:
            progress("rows", start, total)
        chunk = ids[start:start + CHUNK]
        if writer.demos is not None:
            demo_sheet.load(db, writer.demos, chunk)
        for item in _load(db, chunk, categories, writer.needs, rules):
            writer.write(item)
        db.expunge_all()  # read-only: keep the session small on large exports
    if progress is not None:
        progress("summary", total, total)
    described: list[tuple[str, str]] = []
    if request.mode == "filtered":
        if period is not None and not period.is_all:
            described.append(("Додано в базу", period.label))
        described += describe_filters(db, filters)
    writer.summary(mode=request.mode, filters=described,
                   requested=len(request.business_ids), generated=generated)
    return LeadExport(leads=writer.counters["leads"], mode=request.mode)
