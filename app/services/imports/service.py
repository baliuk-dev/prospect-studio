"""Lead import from CSV / Excel: upload -> mapping + preview -> apply -> report.

Safety rules:
- the file is stored under storage/imports with a random name (the original name is
  only metadata); the size and row count are limited (IMPORT_MAX_MB, IMPORT_MAX_ROWS);
- the preview changes nothing in the CRM;
- apply is one transaction and runs once per batch (409 when already applied);
- existing leads are never overwritten: a duplicate is skipped, gets only NEW contacts
  ("add_contacts") or a new lead is created anyway ("create"); with fill_empty only the
  EMPTY fields of the existing lead are filled;
- invalid phones / e-mails / links are not stored (a warning in the report), nothing is
  guessed; a row without a name is an error.
"""
import csv
import io
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationAppError
from app.core.text import normalize_search
from app.models import (
    Business,
    BusinessSource,
    BusinessTag,
    Category,
    Contact,
    Interaction,
)
from app.models.automation import ImportBatch, ImportStatus
from app.models.business import ContactType
from app.models.crm import ActivityEntity
from app.models.mixins import utcnow
from app.models.tags import Tag
from app.schemas.automation import (
    ImportColumn,
    ImportOptions,
    ImportOut,
    ImportPreview,
    ImportReport,
    ImportRequest,
    ImportRowResult,
    ImportSummary,
)
from app.schemas.verification import clean_http_url
from app.services.contacts.base import ContactMethod, FoundContact
from app.services.contacts.store import add_contacts
from app.services.crm import activity
from app.services.crm.common import live_conditions
from app.services.crm.contacts import normalize_contact
from app.services.crm.tags import MAX_PER_LEAD, _link
from app.services.deduplication.normalize import normalize_name
from app.services.exports.xlsx import is_formula_like
from app.services.imports import parse
from app.services.schema_guard import ensure
from app.services.scoring.service import ensure_ready as tags_ready
from app.workers.timeutil import as_utc

SOURCE = "import"
ACTOR = "import"
CHUNK = 500
TABLES = ("import_batches",)
MAX_LIST = 50
CONTACT_FIELDS = {
    "phone": ContactType.PHONE, "email": ContactType.EMAIL,
    "instagram": ContactType.INSTAGRAM, "facebook": ContactType.FACEBOOK,
    "telegram": ContactType.TELEGRAM,
}
FIELD_LABELS = {
    "name": "Назва", "phone": "Телефон", "email": "Email", "website": "Сайт",
    "city": "Місто", "region": "Область", "address": "Адреса", "category": "Категорія",
    "instagram": "Instagram", "facebook": "Facebook", "telegram": "Telegram",
    "note": "Нотатка",
}
ACTION_LABELS = {
    "create": "Буде створено", "skip": "Буде пропущено (уже є в базі)",
    "add_contacts": "Буде додано нові контакти до наявного ліда",
    "file_duplicate": "Повтор у файлі — пропущено", "error": "Помилка",
    "created": "Створено", "skipped": "Пропущено (уже є в базі)",
    "contacts_added": "Додано до наявного ліда", "unchanged": "Без змін (усе вже є)",
}
_SPLIT = re.compile(r"[;\n]|,(?!\d{2}\b)|\s/\s")
_SPLIT_LOOSE = re.compile(r"[;,\s]+")


def ensure_ready(db: Session) -> None:
    ensure(db, TABLES, "1.2.0", "Імпорт")


# ---------- parsed rows ----------

@dataclass
class Row:
    number: int  # 1 = the first data row (the header is row 0)
    name: Optional[str] = None
    name_normalized: str = ""
    city: Optional[str] = None
    region: Optional[str] = None
    address: Optional[str] = None
    website: Optional[str] = None
    category_id: Optional[int] = None
    note: Optional[str] = None
    contacts: list[tuple[str, str, str]] = field(default_factory=list)  # type, raw, normalized
    warnings: list[str] = field(default_factory=list)
    error: Optional[str] = None
    duplicate_of: Optional[int] = None
    duplicate_name: Optional[str] = None
    file_duplicate_of: Optional[int] = None

    @property
    def key(self) -> tuple[str, str]:
        return self.name_normalized, normalize_search(self.city or "")


def _get(db: Session, batch_id: int) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise NotFoundError("Імпорт не знайдено")
    return batch


def batch_out(batch: ImportBatch, *, with_columns: bool = True) -> ImportOut:
    return ImportOut(
        id=batch.id, filename=batch.filename, file_kind=batch.file_kind, status=batch.status,
        total_rows=batch.total_rows or 0, created_count=batch.created_count or 0,
        updated_count=batch.updated_count or 0, duplicate_count=batch.duplicate_count or 0,
        error_count=batch.error_count or 0, created_at=as_utc(batch.created_at),
        applied_at=as_utc(batch.applied_at),
        columns=[ImportColumn(**c) for c in (batch.columns or [])] if with_columns else [],
        mapping=batch.mapping or {}, options=batch.options, error_message=batch.error_message,
    )


def _path(settings: Settings, batch: ImportBatch) -> Path:
    if not batch.stored_name or not re.fullmatch(r"[0-9a-f]{32}\.(csv|xlsx)", batch.stored_name):
        raise AppError("Файл імпорту недоступний", code="import_file_missing", status_code=410)
    path = settings.imports_dir / batch.stored_name
    if not path.is_file():
        raise AppError("Файл імпорту видалено — завантаж його ще раз",
                       code="import_file_missing", status_code=410)
    return path


def _save(upload: UploadFile, settings: Settings, suffix: str) -> tuple[Path, str]:
    settings.imports_dir.mkdir(parents=True, exist_ok=True)
    stored = f"{secrets.token_hex(16)}{suffix}"
    path = settings.imports_dir / stored
    limit = settings.import_max_mb * 1024 * 1024
    written = 0
    try:
        with path.open("wb") as out:
            while chunk := upload.file.read(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    raise AppError(f"Файл завеликий (ліміт {settings.import_max_mb} МБ)",
                                   code="file_too_large", status_code=413)
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if written == 0:
        path.unlink(missing_ok=True)
        raise ValidationAppError("Файл порожній", code="invalid_file")
    return path, stored


def upload(db: Session, file: UploadFile, settings: Settings) -> ImportOut:
    ensure_ready(db)
    filename = Path(file.filename or "").name[:255] or "import"
    kind = parse.file_kind(filename)
    path, stored = _save(file, settings, Path(filename).suffix.lower())
    try:
        headers, rows = parse.read_file(path, kind, settings.import_max_rows)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    columns = []
    for index, header in enumerate(headers):
        samples = [row[index] for row in rows if row[index]][:3]
        columns.append({"index": index, "header": header[:200],
                        "samples": [s[:120] for s in samples],
                        "suggested": parse.suggest(header)})
    batch = ImportBatch(filename=filename, file_kind=kind, stored_name=stored,
                        status=ImportStatus.UPLOADED, columns=columns,
                        mapping=parse.suggest_mapping(headers),
                        options=ImportOptions().model_dump(), total_rows=len(rows))
    db.add(batch)
    db.commit()
    return batch_out(batch)


# ---------- mapping + row analysis ----------

def _mapping(batch: ImportBatch, request: ImportRequest) -> dict[str, int]:
    """field -> column index. Validates the mapping."""
    count = len(batch.columns or [])
    result: dict[str, int] = {}
    for key, value in request.mapping.items():
        if value is None:
            continue
        if not key.isdigit() or int(key) >= count:
            raise ValidationAppError(f"Колонки {key} немає у файлі", code="invalid_mapping")
        if value in result:
            raise ValidationAppError(
                f"Поле «{FIELD_LABELS[value]}» вибрано для кількох колонок. Залиш одну.",
                code="invalid_mapping")
        result[value] = int(key)
    if "name" not in result:
        raise ValidationAppError("Вибери колонку з назвою бізнесу — без неї імпорт неможливий",
                                 code="invalid_mapping")
    return result


def _check_options(db: Session, options: ImportOptions) -> None:
    if options.category_id is not None and db.get(Category, options.category_id) is None:
        raise ValidationAppError("Категорію за замовчуванням не знайдено")
    if options.tag_id is not None:
        tags_ready(db)  # tags = 0008 tables
        if db.get(Tag, options.tag_id) is None:
            raise ValidationAppError("Мітку не знайдено")


def _categories(db: Session) -> dict[str, int]:
    lookup: dict[str, int] = {}
    for category in db.scalars(select(Category)):
        lookup[category.name_search] = category.id
        lookup[normalize_search(category.slug)] = category.id
    return lookup


def _split(kind: str, text: str) -> list[str]:
    parts = _SPLIT_LOOSE.split(text) if kind == ContactType.EMAIL else _SPLIT.split(text)
    return [part.strip() for part in parts if part and part.strip()][:5]


def _row(number: int, cells: list[str], mapping: dict[str, int], options: ImportOptions,
         categories: dict[str, int]) -> Row:
    def value(name: str) -> Optional[str]:
        index = mapping.get(name)
        if index is None:
            return None
        text = cells[index].strip()
        return text or None

    row = Row(number=number)
    name = value("name")
    if not name:
        row.error = "Порожня назва"
        return row
    row.name = name[:255]
    row.name_normalized = normalize_name(row.name)
    if not row.name_normalized:
        row.error = "Назва має містити літери або цифри"
        return row
    row.city = (value("city") or options.default_city or None)
    row.city = row.city[:255] if row.city else None
    region = value("region") or options.default_region
    row.region = region[:255] if region else None
    address = value("address")
    row.address = address[:500] if address else None
    note = value("note")
    row.note = note[:5000] if note else None
    website = value("website")
    if website:
        try:
            row.website = clean_http_url(website)
        except ValueError:
            row.warnings.append(f"Сайт «{website[:80]}» некоректний — не збережено")
    category = value("category")
    if category:
        row.category_id = categories.get(normalize_search(category))
        if row.category_id is None:
            fallback = " (використано категорію за замовчуванням)" if options.category_id else ""
            row.warnings.append(f"Категорію «{category[:60]}» не знайдено{fallback}")
    if row.category_id is None:
        row.category_id = options.category_id
    seen: set[tuple[str, str]] = set()
    for name_, kind in CONTACT_FIELDS.items():
        text = value(name_)
        if not text:
            continue
        for part in _split(kind, text):
            try:
                normalized = normalize_contact(kind, part)
            except ValidationAppError:
                label = FIELD_LABELS[name_]
                row.warnings.append(f"{label} «{part[:60]}» некоректний — не збережено")
                continue
            if (kind, normalized) not in seen:
                seen.add((kind, normalized))
                row.contacts.append((kind, part[:500], normalized))
    return row


def _find_duplicates(db: Session, rows: list[Row]) -> None:
    """Fill duplicate_of (an existing live lead) and file_duplicate_of (an earlier row)."""
    valid = [row for row in rows if row.error is None]
    names = sorted({row.name_normalized for row in valid})
    by_name: dict[str, list[tuple[int, str, Optional[str]]]] = {}
    for start in range(0, len(names), CHUNK):
        chunk = names[start:start + CHUNK]
        for business_id, name, normalized, city in db.execute(
                select(Business.id, Business.name, Business.name_normalized, Business.city_name)
                .where(*live_conditions(), Business.name_normalized.in_(chunk))
                .order_by(Business.id)):
            by_name.setdefault(normalized, []).append((business_id, name, city))
    values = sorted({(kind, norm) for row in valid for kind, _, norm in row.contacts
                     if kind in (ContactType.PHONE, ContactType.EMAIL)})
    by_contact: dict[tuple[str, str], tuple[int, str]] = {}
    plain = sorted({norm for _, norm in values})
    for start in range(0, len(plain), CHUNK):
        chunk = plain[start:start + CHUNK]
        for business_id, name, kind, normalized in db.execute(
                select(Business.id, Business.name, Contact.type, Contact.value_normalized)
                .join(Contact, Contact.business_id == Business.id)
                .where(*live_conditions(), Contact.deleted_at.is_(None),
                       Contact.type.in_((ContactType.PHONE, ContactType.EMAIL)),
                       Contact.value_normalized.in_(chunk))
                .order_by(Business.id)):
            by_contact.setdefault((kind, normalized), (business_id, name))
    seen_keys: dict[tuple[str, str], int] = {}
    seen_names: dict[str, int] = {}
    seen_contacts: dict[tuple[str, str], int] = {}
    for row in valid:
        city = normalize_search(row.city or "")
        for business_id, name, other_city in by_name.get(row.name_normalized, []):
            if not city or normalize_search(other_city or "") == city:
                row.duplicate_of, row.duplicate_name = business_id, name
                break
        if row.duplicate_of is None:
            for kind, _, norm in row.contacts:
                match = by_contact.get((kind, norm))
                if match:
                    row.duplicate_of, row.duplicate_name = match
                    break
        earlier = seen_keys.get(row.key) if city else seen_names.get(row.name_normalized)
        if earlier is None:
            earlier = next((seen_contacts[(k, n)] for k, _, n in row.contacts
                            if (k, n) in seen_contacts), None)
        if earlier is not None:
            row.file_duplicate_of = earlier
            continue
        seen_keys.setdefault(row.key, row.number)
        seen_names.setdefault(row.name_normalized, row.number)
        for kind, _, norm in row.contacts:
            if kind in (ContactType.PHONE, ContactType.EMAIL):
                seen_contacts.setdefault((kind, norm), row.number)


def _analyse(db: Session, settings: Settings, batch: ImportBatch,
             request: ImportRequest) -> list[Row]:
    mapping = _mapping(batch, request)
    _check_options(db, request.options)
    headers, cells = parse.read_file(_path(settings, batch), batch.file_kind,
                                     settings.import_max_rows)
    if len(headers) != len(batch.columns or []):
        raise AppError("Файл імпорту змінився — завантаж його ще раз", code="import_file_changed",
                       status_code=409)
    categories = _categories(db)
    rows = [_row(index + 1, line, mapping, request.options, categories)
            for index, line in enumerate(cells)]
    _find_duplicates(db, rows)
    return rows


def _planned(row: Row, policy: str) -> str:
    if row.error:
        return "error"
    if row.file_duplicate_of is not None:
        return "file_duplicate"
    if row.duplicate_of is not None:
        return {"skip": "skip", "add_contacts": "add_contacts", "create": "create"}[policy]
    return "create"


def _message(row: Row) -> Optional[str]:
    if row.error:
        return row.error
    if row.file_duplicate_of is not None:
        return f"Такий самий бізнес уже є в рядку {row.file_duplicate_of}"
    if row.duplicate_of is not None:
        return f"Схожий лід уже є: «{row.duplicate_name}» (#{row.duplicate_of})"
    return None


def _summary(results: list[ImportRowResult]) -> ImportSummary:
    summary = ImportSummary(total=len(results))
    for item in results:
        if item.action == "error":
            summary.errors += 1
        elif item.action == "file_duplicate":
            summary.file_duplicates += 1
        elif item.duplicate_of is not None:
            summary.duplicates += 1
        else:
            summary.new += 1
        if item.warnings:
            summary.warnings += 1
        if item.action == "created":
            summary.created += 1
        elif item.action in ("skipped", "file_duplicate", "error", "unchanged"):
            summary.skipped += 1
        if item.action == "contacts_added":
            summary.updated += 1
    return summary


def preview(db: Session, settings: Settings, batch_id: int, request: ImportRequest,
            *, limit: int = 200) -> ImportPreview:
    ensure_ready(db)
    batch = _get(db, batch_id)
    if batch.status == ImportStatus.APPLIED:
        raise ConflictError("Цей файл уже імпортовано. Відкрий звіт.", code="import_applied")
    rows = _analyse(db, settings, batch, request)
    policy = request.options.duplicates
    results = [ImportRowResult(row=row.number, name=row.name, action=_planned(row, policy),
                               message=_message(row), duplicate_of=row.duplicate_of,
                               warnings=row.warnings)
               for row in rows]
    batch.mapping = {k: v for k, v in request.mapping.items()}
    batch.options = request.options.model_dump()
    db.commit()
    summary = _summary(results)
    # problems first, so they are visible in the first rows of a large file
    ordered = sorted(results, key=lambda r: (r.action not in ("error", "file_duplicate", "skip",
                                                             "add_contacts")
                                             and not r.warnings, r.row))
    return ImportPreview(batch=batch_out(batch), summary=summary, rows=ordered[:limit])


# ---------- apply ----------

def _found(row: Row, now) -> list[FoundContact]:
    return [FoundContact(type=kind, raw=raw, normalized=norm, source=SOURCE, obtained_at=now,
                         method=ContactMethod.TAG) for kind, raw, norm in row.contacts]


def _tag(db: Session, business_id: int, tag: Optional[Tag], *, new: bool) -> None:
    if tag is None:
        return
    if not new:
        if db.get(BusinessTag, (business_id, tag.id)) is not None:
            return
        count = db.scalar(select(func.count()).select_from(BusinessTag)
                          .where(BusinessTag.business_id == business_id)) or 0
        if count >= MAX_PER_LEAD:
            return
    _link(db, business_id, tag, check=False)
    db.flush()


def _create(db: Session, batch: ImportBatch, row: Row, options: ImportOptions, now,
            tag: Optional[Tag]) -> int:
    business = Business(name=row.name, name_normalized=row.name_normalized,
                        category_id=row.category_id, city_name=row.city,
                        region_name=row.region, address=row.address, website_url=row.website,
                        crm_status=options.crm_status, priority="MEDIUM", is_deleted=False)
    db.add(business)
    db.flush()
    db.add(BusinessSource(business_id=business.id, source=SOURCE,
                          source_id=f"import-{batch.id}-{row.number}", fetched_at=now))
    primary: set[str] = set()
    for kind, raw, norm in row.contacts:
        db.add(Contact(business_id=business.id, type=kind, value_raw=raw, value_normalized=norm,
                       source=SOURCE, obtained_at=now, is_primary=kind not in primary))
        primary.add(kind)
    activity.log(db, business.id, ActivityEntity.BUSINESS, "created", entity_id=business.id,
                 new=f"{business.name} ({batch.filename})"[:500], actor=ACTOR)
    if row.note:
        db.add(Interaction(business_id=business.id, kind="NOTE", text=row.note, occurred_at=now))
    _tag(db, business.id, tag, new=True)
    return business.id


FILLABLE = (("website_url", "website"), ("address", "address"), ("region_name", "region"),
            ("category_id", "category_id"))


def _merge_into(db: Session, row: Row, options: ImportOptions, now,
                tag: Optional[Tag]) -> tuple[int, int]:
    """(contacts added, fields filled) for the existing lead row.duplicate_of."""
    business = db.get(Business, row.duplicate_of)
    if business is None:
        return 0, 0
    present = {(kind, value) for kind, value in db.execute(
        select(Contact.type, Contact.value_normalized).where(Contact.business_id == business.id))}
    fresh = [c for c in _found(row, now) if c.identity not in present]
    added = add_contacts(db, business.id, fresh).added if fresh else 0
    if added:
        stored = {(kind, value) for kind, value in db.execute(
            select(Contact.type, Contact.value_normalized)
            .where(Contact.business_id == business.id))}
        for contact in fresh:
            if contact.identity in stored:
                activity.log(db, business.id, ActivityEntity.CONTACT, "added",
                             field=contact.type, new=contact.raw, actor=ACTOR)
    filled = 0
    if options.fill_empty:
        for attr, source in FILLABLE:
            new_value = getattr(row, source)
            if new_value and getattr(business, attr) in (None, ""):
                old = getattr(business, attr)
                setattr(business, attr, new_value)
                filled += 1
                activity.log(db, business.id, ActivityEntity.BUSINESS, "updated", field=attr,
                             old=old, new=str(new_value), actor=ACTOR)
    if added or filled:
        _tag(db, business.id, tag, new=False)
    return added, filled


def apply(db: Session, settings: Settings, batch_id: int, request: ImportRequest) -> ImportReport:
    ensure_ready(db)
    batch = _get(db, batch_id)
    if batch.status == ImportStatus.APPLIED:
        raise ConflictError("Цей файл уже імпортовано. Відкрий звіт.", code="import_applied")
    rows = _analyse(db, settings, batch, request)
    options = request.options
    tag = db.get(Tag, options.tag_id) if options.tag_id else None
    now = utcnow()
    results: list[ImportRowResult] = []
    contacts_added = 0
    try:
        for row in rows:
            action = _planned(row, options.duplicates)
            result = ImportRowResult(row=row.number, name=row.name, action=action,
                                     message=_message(row),
                                     duplicate_of=row.duplicate_of, warnings=row.warnings)
            if action == "create":
                result.business_id = _create(db, batch, row, options, now, tag)
                result.action = "created"
            elif action == "skip":
                result.action = "skipped"
                result.business_id = row.duplicate_of
            elif action == "add_contacts":
                added, filled = _merge_into(db, row, options, now, tag)
                contacts_added += added
                result.business_id = row.duplicate_of
                result.action = "contacts_added" if added or filled else "unchanged"
                if added or filled:
                    parts = []
                    if added:
                        parts.append(f"нових контактів: {added}")
                    if filled:
                        parts.append(f"заповнено порожніх полів: {filled}")
                    result.message = f"{result.message}. Додано {', '.join(parts)}"
            results.append(result)
        summary = _summary(results)
        summary.contacts_added = contacts_added
        batch.status = ImportStatus.APPLIED
        batch.applied_at = now
        batch.mapping = {k: v for k, v in request.mapping.items()}
        batch.options = options.model_dump()
        batch.created_count = summary.created
        batch.updated_count = summary.updated
        batch.duplicate_count = summary.duplicates + summary.file_duplicates
        batch.error_count = summary.errors
        batch.report = {"summary": summary.model_dump(),
                        "rows": [item.model_dump() for item in results]}
        db.commit()
    except BaseException:
        db.rollback()
        raise
    _path(settings, batch).unlink(missing_ok=True)  # the data is in the CRM and the report
    return ImportReport(batch=batch_out(batch), summary=summary, rows=results)


# ---------- list / report ----------

def list_batches(db: Session) -> list[ImportOut]:
    ensure_ready(db)
    batches = db.scalars(select(ImportBatch).order_by(ImportBatch.created_at.desc(),
                                                      ImportBatch.id.desc()).limit(MAX_LIST))
    return [batch_out(batch, with_columns=False) for batch in batches]


def report(db: Session, batch_id: int) -> ImportReport:
    ensure_ready(db)
    batch = _get(db, batch_id)
    data = batch.report or {}
    return ImportReport(batch=batch_out(batch),
                        summary=ImportSummary(**(data.get("summary") or {})),
                        rows=[ImportRowResult(**row) for row in data.get("rows") or []])


def _csv_cell(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text and is_formula_like(text) else text


def report_csv(db: Session, batch_id: int) -> tuple[str, bytes]:
    data = report(db, batch_id)
    if data.batch.status != ImportStatus.APPLIED:
        raise ConflictError("Звіт буде після імпорту", code="import_not_applied")
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Рядок", "Назва", "Результат", "Пояснення", "ID ліда", "Дублікат ID",
                     "Попередження"])
    for row in data.rows:
        writer.writerow([_csv_cell(v) for v in (
            row.row, row.name, ACTION_LABELS.get(row.action, row.action), row.message,
            row.business_id, row.duplicate_of, " | ".join(row.warnings))])
    return f"import-{batch_id}-report.csv", ("\ufeff" + out.getvalue()).encode("utf-8")


def delete_batch(db: Session, settings: Settings, batch_id: int) -> None:
    """Forget a NOT applied upload (the file is deleted). Applied batches keep the report."""
    ensure_ready(db)
    batch = _get(db, batch_id)
    if batch.status == ImportStatus.APPLIED:
        raise ConflictError("Звіт виконаного імпорту не видаляється", code="import_applied")
    if batch.stored_name and re.fullmatch(r"[0-9a-f]{32}\.(csv|xlsx)", batch.stored_name):
        (settings.imports_dir / batch.stored_name).unlink(missing_ok=True)
    db.delete(batch)
    db.commit()

