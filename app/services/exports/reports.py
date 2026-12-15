"""Report export to .xlsx: the same numbers as /reports (one build_report call), every
section on its own sheet, for the filters and the period chosen on the page."""
from datetime import datetime

from app.schemas.exports import REPORT_SECTIONS, ExportOption, ReportExportOptions
from app.schemas.reports import ReportOut
from app.services.exports.xlsx import Book, Column
from app.services.reports.period import to_local

SECTION_TITLES = {
    "overview": "Загальне",
    "funnel": "Воронка CRM",
    "geography": "Міста й області",
    "categories": "Категорії",
    "websites": "Сайти",
    "contacts": "Контакти",
    "activity": "Активність CRM",
    "timeline": "Динаміка",
}
BUCKETS = {"day": "день", "week": "тиждень", "month": "місяць", "year": "рік"}


def report_export_options() -> ReportExportOptions:
    return ReportExportOptions(sections=[ExportOption(key=key, label=SECTION_TITLES[key])
                                         for key in REPORT_SECTIONS])


def _overview(book: Book, report: ReportOut, generated: datetime) -> None:
    sheet = book.key_value(SECTION_TITLES["overview"])
    o = report.overview
    sheet.title("PROSPECT STUDIO — звіт по базі лідів")
    sheet.section("Параметри", "Значення")
    sheet.row("Сформовано", to_local(generated, report.period.tz_offset),
              kinds=("text", "datetime"))
    sheet.row("Часовий пояс", report.period.zone)
    for item in report.filters:
        sheet.row(item.label, item.value)
    sheet.section("CRM", "Лідів")
    for label, value in (
        ("Усього лідів", o.total), ("Нові", o.new), ("У роботі", o.in_work),
        ("Зацікавлені", o.interested), ("Клієнти", o.clients), ("Відмови", o.rejected),
        ("Не контактувати", o.do_not_contact),
    ):
        sheet.row(label, value, kinds=("text", "int"))
    sheet.section("Контакти й сайти", "Бізнесів")
    for label, value in (
        ("З контактами", o.with_contacts), ("Без контактів", o.without_contacts),
        ("Відсутність сайту підтверджена вручну", o.confirmed_no_website),
        ("Сайт є (знайдено або підтверджено)", o.website_found),
        ("Невизначений результат перевірки", o.uncertain),
    ):
        sheet.row(label, value, kinds=("text", "int"))
    sheet.section("Примітки")
    for note in report.notes:
        sheet.row(note)


def _funnel(book: Book, report: ReportOut) -> None:
    sheet = book.sheet(SECTION_TITLES["funnel"], [
        Column("Розріз", 14), Column("Значення", 22), Column("Бізнесів", 11, "int"),
        Column("Частка", 10, "percent")])
    for item in report.funnel.statuses:
        sheet.append(["CRM-статус", item.label, item.count, item.share])
    for item in report.funnel.priorities:
        sheet.append(["Пріоритет", item.label, item.count, item.share])


def _geography(book: Book, report: ReportOut) -> None:
    g = report.geography
    cities = book.sheet("Міста", [
        Column("Місто", 26), Column("Область", 26), Column("Лідів", 9, "int"),
        Column("Частка", 10, "percent"), Column("Найбільші категорії", 50)])
    for city in g.cities:
        cities.append([city.name, city.region, city.count, city.share,
                       "; ".join(f"{c.name}: {c.count}" for c in city.top_categories) or None])
    if g.unknown_city:
        cities.append(["(місто не вказано)", None, g.unknown_city,
                       g.unknown_city / g.total if g.total else None, None])
    regions = book.sheet("Області", [
        Column("Область", 30), Column("Лідів", 9, "int"), Column("Частка", 10, "percent"),
        Column("Міст", 8, "int")])
    for region in g.regions:
        regions.append([region.name or "(область не вказана)", region.count, region.share,
                        region.cities])


def _categories(book: Book, report: ReportOut) -> None:
    statuses = report.funnel.statuses
    sheet = book.sheet(SECTION_TITLES["categories"], [
        Column("Категорія", 28), Column("Лідів", 9, "int"), Column("Частка", 10, "percent"),
        *[Column(item.label, 13, "int") for item in statuses]])
    for item in report.categories.items:
        sheet.append([item.name, item.count, item.share,
                      *[item.statuses.get(s.key, 0) for s in statuses]])


def _websites(book: Book, report: ReportOut) -> None:
    sheet = book.sheet(SECTION_TITLES["websites"], [
        Column("Чинний статус сайту", 36), Column("Ручне рішення", 14),
        Column("Бізнесів", 11, "int"), Column("Частка", 10, "percent")])
    for item in report.websites.items:
        sheet.append([item.label, "Так" if item.manual else "Ні", item.count, item.share])


def _contacts(book: Book, report: ReportOut) -> None:
    c = report.contacts
    sheet = book.sheet(SECTION_TITLES["contacts"], [
        Column("Показник", 36), Column("Кількість", 11, "int"), Column("Частка", 10, "percent")])
    total = c.total
    for label, value in (
        ("Бізнеси з телефоном", c.with_phone), ("Бізнеси з email", c.with_email),
        ("Бізнеси із соцмережами", c.with_social), ("Бізнеси з кількома контактами",
                                                    c.with_multiple),
        ("Бізнеси з контактами", c.with_any), ("Бізнеси без контактів", c.without),
    ):
        sheet.append([label, value, value / total if total else None])
    sheet.append(["Контактів усього", c.contacts_total, None])
    for item in c.by_type:
        sheet.append([f"Контакти: {item.label}", item.count, item.share])


def _activity(book: Book, report: ReportOut) -> None:
    a = report.activity
    sheet = book.sheet(SECTION_TITLES["activity"], [
        Column("Показник", 44), Column("Кількість", 11, "int"), Column("Примітка", 34)])
    sheet.append(["Взаємодій за період", a.interactions_total, None])
    for item in a.by_kind:
        sheet.append([f"Взаємодії: {item.label}", item.count, None])
    sheet.append(["Нагадувань створено за період", a.reminders_created, None])
    sheet.append(["Нагадувань виконано за період", a.reminders_done, None])
    sheet.append(["Нагадувань закрито через «Не контактувати»", a.reminders_closed_dnc, None])
    sheet.append(["Активні нагадування", a.reminders_active, "на момент формування"])
    sheet.append(["Прострочені нагадування", a.reminders_overdue, "на момент формування"])
    sheet.append(["Змін CRM-статусу за період", a.status_changes, None])
    for item in a.status_changes_to:
        sheet.append([f"Переведено в «{item.label}»", item.count, None])


def _timeline(book: Book, report: ReportOut) -> None:
    t = report.timeline
    sheet = book.sheet(SECTION_TITLES["timeline"], [
        Column("Початок інтервалу", 17, "date"), Column("Інтервал", 16),
        Column("Нових лідів", 12, "int"), Column("Взаємодій", 11, "int"),
        Column("Змін CRM-статусу", 16, "int")])
    for point in t.points:
        sheet.append([point.start, f"{point.label} ({BUCKETS.get(t.bucket, '')})",
                      point.leads_created, point.interactions, point.status_changes])


WRITERS = {
    "funnel": _funnel, "geography": _geography, "categories": _categories,
    "websites": _websites, "contacts": _contacts, "activity": _activity,
    "timeline": _timeline,
}


def fill_report(book: Book, report: ReportOut, sections: list[str],
                generated: datetime) -> None:
    """The overview sheet (parameters, filters, period) always comes first."""
    _overview(book, report, generated)
    for key in REPORT_SECTIONS:
        if key in sections and key in WRITERS:
            WRITERS[key](book, report)
