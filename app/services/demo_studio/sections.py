"""Section library: the 14 reusable section types, their fields and layout variants.

One declaration serves three purposes: the Pydantic content models of site_spec are
built from it (spec.py), the editor builds its forms from it (GET /api/demo-studio/catalog)
and the generator / renderer read the placeholders ("Додайте ...") from it. Fields are
plain data: text, never HTML.
"""
from dataclasses import dataclass, field
from typing import Any

ICONS = (
    "spark", "coffee", "cup", "utensils", "wine", "leaf", "wifi", "sun", "truck", "bag",
    "card", "heart", "scissors", "comb", "tooth", "stethoscope", "pulse", "shield", "wrench",
    "car", "gauge", "bed", "key", "bath", "parking", "clock", "map", "phone", "chat", "gift",
    "tag", "check", "home", "users", "calendar", "accessible", "snow", "smoke-free",
)
ICON_LABELS = {
    "spark": "Іскра", "coffee": "Кава", "cup": "Чашка", "utensils": "Прибори", "wine": "Келих",
    "leaf": "Листок", "wifi": "Wi-Fi", "sun": "Сонце", "truck": "Доставка", "bag": "Пакет",
    "card": "Картка", "heart": "Серце", "scissors": "Ножиці", "comb": "Гребінець",
    "tooth": "Зуб", "stethoscope": "Стетоскоп", "pulse": "Пульс", "shield": "Щит",
    "wrench": "Ключ", "car": "Авто", "gauge": "Діагностика", "bed": "Ліжко",
    "key": "Ключ від номера",
    "bath": "Ванна", "parking": "Паркування", "clock": "Годинник", "map": "Мапа",
    "phone": "Телефон", "chat": "Повідомлення", "gift": "Подарунок", "tag": "Цінник",
    "check": "Позначка", "home": "Дім", "users": "Люди", "calendar": "Календар",
    "accessible": "Доступність", "snow": "Кондиціонер", "smoke-free": "Без куріння",
}

ACTION_KINDS = (
    ("none", "Без кнопки"),
    ("call", "Зателефонувати (перший телефон)"),
    ("email", "Написати на e-mail"),
    ("messenger", "Месенджер / соцмережа (перша з контактів)"),
    ("section", "Перейти до секції"),
    ("link", "Посилання (https://)"),
)

EFFECTS = (
    ("none", "Без анімації"),
    ("fade-in", "Поява (fade-in)"),
    ("fade-up", "Поява знизу (fade-up)"),
    ("slide-in", "Виїзд збоку (slide-in)"),
    ("scale-in", "Збільшення (scale-in)"),
    ("reveal", "Відкриття маскою (reveal)"),
)
DURATIONS = (("fast", "Швидко"), ("normal", "Звичайно"), ("slow", "Повільно"))
HOVERS = (("none", "Без ефекту"), ("lift", "Підйом"), ("glow", "Підсвітка"),
          ("zoom", "Збільшення фото"))
BACKGROUNDS = (("default", "Основний"), ("muted", "Приглушений"), ("accent", "Акцентний"),
               ("contrast", "Контрастний"))
ALIGNS = (("start", "Ліворуч"), ("center", "По центру"))
WIDTHS = (("narrow", "Вузька"), ("normal", "Звичайна"), ("wide", "Широка"))
SPACINGS = (("compact", "Щільно"), ("normal", "Звичайно"), ("airy", "Просторо"))


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    kind: str  # text | textarea | bool | select | icon | image | action | list
    max_length: int = 200
    options: tuple[tuple[str, str], ...] = ()
    item: tuple["FieldDef", ...] = ()
    max_items: int = 0
    default: Any = None
    hint: str = ""

    def describe(self) -> dict:
        data: dict = {"key": self.key, "label": self.label, "kind": self.kind}
        if self.kind in ("text", "textarea"):
            data["max_length"] = self.max_length
        if self.kind == "select":
            data["options"] = [{"key": k, "label": v} for k, v in self.options]
        if self.kind == "icon":
            data["options"] = [{"key": k, "label": ICON_LABELS[k]} for k in ICONS]
        if self.kind == "list":
            data["item"] = [f.describe() for f in self.item]
            data["max_items"] = self.max_items
        if self.default is not None:
            data["default"] = self.default
        if self.hint:
            data["hint"] = self.hint
        return data


@dataclass(frozen=True)
class SectionType:
    key: str
    label: str
    description: str
    fields: tuple[FieldDef, ...]
    variants: tuple[tuple[str, str], ...]
    # Placeholders shown in the editor preview when a field is empty (never published).
    placeholders: dict = field(default_factory=dict)
    nav: bool = True

    @property
    def variant_keys(self) -> tuple[str, ...]:
        return tuple(key for key, _ in self.variants)

    def describe(self) -> dict:
        return {
            "key": self.key, "label": self.label, "description": self.description,
            "fields": [f.describe() for f in self.fields],
            "variants": [{"key": k, "label": v} for k, v in self.variants],
            "placeholders": dict(self.placeholders), "nav": self.nav,
        }


def T(key, label, max_length=200, hint=""):
    return FieldDef(key, label, "text", max_length=max_length, hint=hint)


def TA(key, label, max_length=1000, hint=""):
    return FieldDef(key, label, "textarea", max_length=max_length, hint=hint)


def IMG(key="image", label="Фото"):
    return FieldDef(key, label, "image")


def ACT(key, label):
    return FieldDef(key, label, "action")


def B(key, label, default=True):
    return FieldDef(key, label, "bool", default=default)


def LIST(key, label, item, max_items, hint=""):
    return FieldDef(key, label, "list", item=tuple(item), max_items=max_items, hint=hint)


HEAD = (T("heading", "Заголовок секції", 140),
        TA("lede", "Вступ", 600, "Кілька речень про цю частину сайту"))

SECTION_TYPES: dict[str, SectionType] = {}


def _add(section: SectionType) -> None:
    SECTION_TYPES[section.key] = section


_add(SectionType(
    "hero", "Hero — перший екран", "Назва, короткий опис і головні кнопки.",
    (T("eyebrow", "Надзаголовок", 90), T("title", "Заголовок", 140),
     TA("subtitle", "Підзаголовок", 400, "Одне-два речення: чим ви корисні клієнту"),
     IMG("image", "Фото першого екрана"), ACT("primary", "Головна кнопка"),
     ACT("secondary", "Друга кнопка"),
     B("show_facts", "Показати місто, адресу й телефон")),
    (("centered", "По центру"), ("split", "Текст і фото"), ("full", "На весь екран")),
    {"subtitle": "Додайте короткий опис закладу", "image": "Додайте фото першого екрана"},
    nav=False,
))
_add(SectionType(
    "about", "Про нас", "Розповідь про бізнес, фото й короткі факти.",
    HEAD + (TA("body", "Текст", 3000), IMG("image", "Фото"), IMG("image_2", "Друге фото"),
            LIST("facts", "Факти", (T("label", "Назва", 60), T("value", "Значення", 120)), 8,
                 "Лише перевірені факти: рік відкриття, кількість місць тощо")),
    (("split", "Текст і фото"), ("stacked", "Текст над фото"), ("media", "Фото-колаж")),
    {"lede": "Додайте опис закладу", "image": "Додайте фотографії"},
))
_add(SectionType(
    "services", "Послуги", "Перелік послуг або напрямів з описом.",
    HEAD + (LIST("items", "Послуги", (
        T("title", "Назва", 100), TA("text", "Опис", 400), T("price", "Ціна", 60),
        T("duration", "Тривалість", 60), FieldDef("icon", "Іконка", "icon", default="spark"),
        IMG("image", "Фото")), 24),),
    (("grid", "Сітка"), ("list", "Список"), ("cards", "Картки з фото")),
    {"items": "Заповніть перелік послуг"},
))
_add(SectionType(
    "menu", "Меню", "Позиції меню з групами, описом і ціною.",
    HEAD + (LIST("items", "Позиції", (
        T("group", "Розділ меню", 60), T("name", "Назва", 100), TA("description", "Опис", 300),
        T("price", "Ціна", 40), T("tag", "Позначка", 30), IMG("image", "Фото")), 60),
        T("note", "Примітка під меню", 300)),
    (("list", "Список"), ("columns", "Дві колонки"), ("cards", "Картки з фото")),
    {"items": "Заповніть меню: назви, опис і актуальні ціни"},
))
_add(SectionType(
    "pricing", "Прайс", "Ціни на послуги, згруповані за розділами.",
    HEAD + (LIST("items", "Рядки прайсу", (
        T("group", "Розділ", 60), T("name", "Послуга", 100), T("price", "Ціна", 40),
        T("duration", "Тривалість", 40), T("note", "Примітка", 160)), 60),
        T("note", "Примітка під прайсом", 300)),
    (("table", "Таблиця"), ("cards", "Картки")),
    {"items": "Додайте актуальні ціни"},
))
_add(SectionType(
    "gallery", "Галерея", "Фотографії з підписами.",
    HEAD + (LIST("images", "Фото", (
        IMG("image", "Фото"), T("caption", "Підпис", 140),
        T("alt", "Опис для незрячих (alt)", 160)), 24),),
    (("grid", "Сітка"), ("carousel", "Стрічка"), ("masonry", "Мозаїка")),
    {"images": "Додайте фотографії"},
))
_add(SectionType(
    "team", "Команда", "Люди, які працюють з клієнтами.",
    HEAD + (LIST("members", "Люди", (
        T("name", "Ім'я", 80), T("role", "Роль", 80), TA("bio", "Коротко", 300),
        IMG("photo", "Фото")), 16, "Лише справжні люди зі згоди на публікацію"),),
    (("grid", "Сітка"), ("row", "Стрічка")),
    {"members": "Додайте команду: імена, ролі й фото (зі згоди)"},
))
_add(SectionType(
    "advantages", "Переваги", "Особливості, обладнання, зручності.",
    HEAD + (LIST("items", "Пункти", (
        T("title", "Назва", 80), TA("text", "Опис", 300),
        FieldDef("icon", "Іконка", "icon", default="check")), 12),),
    (("grid", "Сітка"), ("list", "Список")),
    {"items": "Додайте особливості закладу"},
))
_add(SectionType(
    "testimonials", "Відгуки", "Справжні відгуки клієнтів (з дозволу авторів).",
    HEAD + (LIST("items", "Відгуки", (
        TA("quote", "Текст відгуку", 600), T("author", "Автор", 80),
        T("source", "Де залишено", 80)), 12,
        "Лише справжні відгуки: застосунок їх не вигадує"),),
    (("grid", "Сітка"), ("single", "По одному")),
    {"items": "Додайте справжні відгуки клієнтів (з дозволу авторів)"},
))
_add(SectionType(
    "faq", "Питання й відповіді", "Часті питання клієнтів.",
    HEAD + (LIST("items", "Питання", (T("question", "Питання", 200),
                                      TA("answer", "Відповідь", 1000)), 20),),
    (("accordion", "Розгортання"), ("columns", "Дві колонки")),
    {"items": "Додайте питання, які часто ставлять клієнти"},
))
_add(SectionType(
    "cta", "Заклик до дії", "Великий блок із кнопками.",
    (T("heading", "Заголовок", 140), TA("text", "Текст", 400), ACT("primary", "Головна кнопка"),
     ACT("secondary", "Друга кнопка")),
    (("banner", "Банер"), ("split", "Текст і кнопки")),
    {"text": "Додайте текст заклику"},
    nav=False,
))
_add(SectionType(
    "contact", "Контакти", "Адреса, телефони, e-mail, соцмережі й графік.",
    HEAD + (B("show_hours", "Показати графік роботи"), B("show_map", "Посилання на мапу"),
            B("show_socials", "Соцмережі"), T("note", "Примітка", 300)),
    (("split", "Дві колонки"), ("cards", "Картки")),
    {"hours": "Додайте графік роботи", "address": "Додайте адресу",
     "phone": "Додайте телефон"},
))
_add(SectionType(
    "location", "Локація", "Де знаходиться заклад і як дістатися.",
    HEAD + (TA("directions", "Як дістатися", 600), IMG("image", "Фото входу чи вулиці"),
            B("show_map", "Посилання на мапу")),
    (("split", "Текст і мапа"), ("stacked", "Одна колонка")),
    {"address": "Додайте адресу", "directions": "Додайте, як вас знайти"},
))
_add(SectionType(
    "booking", "Запис / бронювання", "Як записатися: кнопки на справжні контакти.",
    HEAD + (ACT("primary", "Головна кнопка"), ACT("secondary", "Друга кнопка"),
            TA("note", "Умови", 600)),
    (("panel", "Панель"), ("split", "Текст і кнопки")),
    {"channels": "Додайте телефон або месенджер для запису",
     "note": "Додайте умови запису чи бронювання"},
))

SECTION_KEYS = tuple(SECTION_TYPES)
LIMITS = {"sections": 30, "body_bytes": 1_000_000}


def field_map(section_type: str) -> dict[str, FieldDef]:
    return {f.key: f for f in SECTION_TYPES[section_type].fields}


def image_paths(section_type: str) -> list[tuple[str, ...]]:
    """Where a section's content references uploaded images: ("image",) or ("images", "image")."""
    paths: list[tuple[str, ...]] = []
    for f in SECTION_TYPES[section_type].fields:
        if f.kind == "image":
            paths.append((f.key,))
        elif f.kind == "list":
            paths.extend((f.key, sub.key) for sub in f.item if sub.kind == "image")
    return paths
