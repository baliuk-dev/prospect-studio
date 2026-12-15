"""Ten category templates: which sections a business of the category needs, in which
order, under which headings, and how the editor names their fields.

Headings ("Меню", "Номери") are structure, not facts. Content (descriptions, prices,
names of people, hours) is never invented: it comes from the database or from a person,
and until then the editor preview shows a placeholder ("Додайте ...").
A database category is mapped to a template by slug (seeded categories) or by keywords
of its name (custom categories); nothing is written to the categories table.
"""
import re
from dataclasses import dataclass
from typing import Optional

from app.services.demo_studio.spec import TEMPLATE_KEYS


@dataclass(frozen=True)
class SectionRecipe:
    id: str
    type: str
    title: str
    heading: str = ""
    preset: Optional[str] = None
    variant: Optional[str] = None
    in_nav: bool = True


@dataclass(frozen=True)
class CtaRecipe:
    target: str          # section id, or "call" / "contact"
    label: str


@dataclass(frozen=True)
class Template:
    key: str
    label: str
    singular: str
    description: str
    icon: str
    schema_type: str
    db_slugs: tuple[str, ...]
    keywords: tuple[str, ...]
    sections: tuple[SectionRecipe, ...]
    primary: CtaRecipe
    secondary: CtaRecipe
    about_placeholder: str
    booking_label: str = "Зателефонувати"
    recommended_design: str = "apple_glass"

    def describe(self) -> dict:
        return {
            "key": self.key, "label": self.label, "singular": self.singular,
            "description": self.description, "icon": self.icon,
            "recommended_design": self.recommended_design,
            "sections": [{"id": s.id, "type": s.type, "title": s.title, "preset": s.preset}
                         for s in self.sections],
        }


# Roles of sections inside a template: editor labels and placeholders.
PRESETS: dict[str, dict] = {
    "atmosphere": {"placeholders": {"lede": "Опишіть атмосферу: інтер'єр, музику, настрій",
                                    "image": "Додайте фото залу"}},
    "interior": {"placeholders": {"lede": "Опишіть інтер'єр", "image": "Додайте фото інтер'єру"}},
    "concept": {"placeholders": {"lede": "Додайте опис концепції ресторану: кухня, шеф, ідея"}},
    "signature": {"placeholders": {"items": "Додайте фірмові страви з фото й описом"},
                  "labels": {"items": "Фірмові страви", "name": "Страва"}},
    "drinks": {"placeholders": {"items": "Додайте каву й напої з актуальними цінами"},
               "labels": {"items": "Напої", "name": "Напій"}},
    "menu": {"labels": {"name": "Страва"}},
    "features": {"placeholders": {"items": "Додайте особливості закладу"}},
    "benefits": {"placeholders": {"items": "Додайте ваші переваги"}},
    "equipment": {"placeholders": {"items": "Додайте обладнання, з яким ви справді працюєте"},
                  "labels": {"items": "Обладнання", "title": "Обладнання"}},
    "amenities": {"placeholders": {"items": "Додайте зручності готелю"},
                  "labels": {"items": "Зручності"}},
    "barbers": {"placeholders": {"members": "Додайте барберів: імена, фото (зі згоди)"},
                "labels": {"members": "Барбери"}},
    "masters": {"placeholders": {"members": "Додайте майстрів: імена, спеціалізація, фото"},
                "labels": {"members": "Майстри"}},
    "doctors": {"placeholders": {"members": "Додайте лікарів: імена, спеціалізація, фото"},
                "labels": {"members": "Лікарі", "role": "Спеціалізація"}},
    "specialists": {"placeholders": {"members": "Додайте спеціалістів: імена, напрям, фото"},
                    "labels": {"members": "Спеціалісти", "role": "Напрям"}},
    "works": {"placeholders": {"images": "Додайте фото ваших робіт"}},
    "directions": {"placeholders": {"items": "Додайте напрями медицини"},
                   "labels": {"items": "Напрями", "title": "Напрям"}},
    "rooms": {"placeholders": {"items": "Додайте номери: опис, місткість і ціни"},
              "labels": {"items": "Номери", "title": "Номер", "price": "Ціна за ніч",
                         "duration": "Місткість"}},
    "conditions": {"placeholders": {"items": "Додайте умови: заїзд і виїзд, оплата, правила"},
                   "labels": {"items": "Умови", "question": "Умова", "answer": "Деталі"}},
    "categories": {"placeholders": {"items": "Додайте категорії товарів"},
                   "labels": {"items": "Категорії", "title": "Категорія"}},
    "assortment": {"placeholders": {"items": "Додайте товари з актуальними цінами"},
                   "labels": {"items": "Товари", "group": "Категорія", "name": "Товар"}},
    "appointment": {"placeholders": {"channels": "Додайте телефон або месенджер для запису",
                                     "note": "Додайте умови запису"}},
    "reservation": {"placeholders": {"note": "Додайте умови бронювання"}},
}


def S(id, type, title, heading="", preset=None, variant=None, in_nav=True):
    return SectionRecipe(id, type, title, heading or title, preset, variant, in_nav)


HERO = S("hero", "hero", "Головна", in_nav=False)
CONTACT = S("contact", "contact", "Контакти")
GALLERY = S("gallery", "gallery", "Галерея")

TEMPLATES: dict[str, Template] = {t.key: t for t in (
    Template(
        "cafe", "Кафе", "Кафе", "Затишний заклад: меню, атмосфера, особливості й контакти.",
        "utensils", "CafeOrCoffeeShop", ("cafe",),
        ("кафе", "їдальн", "столов", "бістро", "фастфуд"),
        (HERO, S("about", "about", "Про заклад"),
         S("atmosphere", "about", "Атмосфера", preset="atmosphere", variant="media"),
         S("menu", "menu", "Меню", preset="menu"),
         S("features", "advantages", "Особливості", preset="features"), GALLERY, CONTACT),
        CtaRecipe("menu", "Меню"), CtaRecipe("call", "Зателефонувати"),
        "Додайте опис закладу", recommended_design="apple_glass",
    ),
    Template(
        "restaurant", "Ресторан", "Ресторан",
        "Концепція, меню, фірмові страви, інтер'єр і бронювання столу.",
        "wine", "Restaurant", ("restaurant",), ("ресторан", "трактор", "корчм", "піцер"),
        (HERO, S("concept", "about", "Концепція", "Концепція ресторану", preset="concept"),
         S("menu", "menu", "Меню", preset="menu"),
         S("signature", "menu", "Фірмові страви", preset="signature", variant="cards"),
         S("interior", "about", "Інтер'єр", preset="interior", variant="media"), GALLERY,
         S("booking", "booking", "Бронювання", "Бронювання столу", preset="reservation"),
         CONTACT),
        CtaRecipe("booking", "Забронювати стіл"), CtaRecipe("menu", "Меню"),
        "Додайте опис ресторану", booking_label="Забронювати телефоном",
        recommended_design="premium_dark",
    ),
    Template(
        "coffee_shop", "Кав'ярня", "Кав'ярня", "Кава й напої, меню, атмосфера та як знайти.",
        "coffee", "CafeOrCoffeeShop", ("coffee-shop",), ("кав'ярн", "кава", "кав'", "coffee"),
        (HERO, S("about", "about", "Про кав'ярню"),
         S("drinks", "menu", "Кава та напої", preset="drinks", variant="cards"),
         S("menu", "menu", "Меню", preset="menu"),
         S("atmosphere", "about", "Атмосфера", preset="atmosphere", variant="media"), GALLERY,
         S("location", "location", "Локація", "Як нас знайти"), CONTACT),
        CtaRecipe("drinks", "Кава та напої"), CtaRecipe("location", "Як знайти"),
        "Додайте опис кав'ярні", recommended_design="editorial_minimal",
    ),
    Template(
        "barbershop", "Барбершоп", "Барбершоп",
        "Послуги, прайс, барбери, інтер'єр і запис на стрижку.",
        "scissors", "HairSalon", ("barbershop",), ("барбер", "barber"),
        (HERO, S("services", "services", "Послуги"), S("pricing", "pricing", "Прайс"),
         S("team", "team", "Барбери", preset="barbers"),
         S("interior", "about", "Інтер'єр", preset="interior", variant="media"), GALLERY,
         S("booking", "booking", "Запис", "Запис на стрижку", preset="appointment"), CONTACT),
        CtaRecipe("booking", "Записатися"), CtaRecipe("pricing", "Ціни"),
        "Додайте опис барбершопу", booking_label="Записатися телефоном",
        recommended_design="modern_motion",
    ),
    Template(
        "beauty_salon", "Салон краси", "Салон краси",
        "Про салон, послуги, прайс, майстри, роботи й онлайн-запис.",
        "spark", "BeautySalon", ("beauty-salon", "hairdresser"),
        ("салон", "краси", "beauty", "перукар", "манікюр", "нігт", "косметолог", "брів", "spa"),
        (HERO, S("about", "about", "Про салон"), S("services", "services", "Послуги"),
         S("pricing", "pricing", "Прайс"), S("team", "team", "Майстри", preset="masters"),
         S("works", "gallery", "Роботи", "Наші роботи", preset="works", variant="grid"),
         GALLERY, S("booking", "booking", "Запис", preset="appointment"), CONTACT),
        CtaRecipe("booking", "Записатися"), CtaRecipe("services", "Послуги"),
        "Додайте опис салону", booking_label="Записатися телефоном",
        recommended_design="apple_glass",
    ),
    Template(
        "dentistry", "Стоматологія", "Стоматологія",
        "Про клініку, послуги, лікарі, обладнання, переваги, питання й запис.",
        "tooth", "Dentist", ("dentist",), ("стомат", "дент", "dental", "зуб"),
        (HERO, S("about", "about", "Про клініку"), S("services", "services", "Послуги"),
         S("team", "team", "Лікарі", preset="doctors"),
         S("equipment", "advantages", "Обладнання", preset="equipment"),
         S("benefits", "advantages", "Переваги", preset="benefits"),
         S("faq", "faq", "Питання", "Питання й відповіді"),
         S("booking", "booking", "Запис", "Запис на прийом", preset="appointment"), CONTACT),
        CtaRecipe("booking", "Записатися на прийом"), CtaRecipe("services", "Послуги"),
        "Додайте опис клініки", booking_label="Записатися телефоном",
        recommended_design="apple_glass",
    ),
    Template(
        "medical_center", "Медичний центр", "Медичний центр",
        "Напрями медицини, послуги, спеціалісти, обладнання, питання й запис.",
        "stethoscope", "MedicalClinic", ("medical-center",),
        ("медич", "клінік", "лікар", "діагност", "амбулатор", "поліклін", "clinic"),
        (HERO, S("about", "about", "Про центр"),
         S("directions", "services", "Напрями", "Напрями медицини", preset="directions",
           variant="grid"),
         S("services", "services", "Послуги", variant="list"),
         S("team", "team", "Спеціалісти", preset="specialists"),
         S("equipment", "advantages", "Обладнання", preset="equipment"),
         S("faq", "faq", "Питання", "Питання й відповіді"),
         S("booking", "booking", "Запис", "Запис до лікаря", preset="appointment"), CONTACT),
        CtaRecipe("booking", "Записатися"), CtaRecipe("directions", "Напрями"),
        "Додайте опис медичного центру", booking_label="Записатися телефоном",
        recommended_design="editorial_minimal",
    ),
    Template(
        "auto_service", "Автосервіс", "Автосервіс",
        "Послуги, прайс, обладнання, переваги й фото виконаних робіт.",
        "wrench", "AutoRepair", ("car-service", "car-wash"),
        ("авто", "сто", "шиномонтаж", "вулканізац", "мийк", "car"),
        (HERO, S("about", "about", "Про автосервіс"), S("services", "services", "Послуги"),
         S("pricing", "pricing", "Прайс"),
         S("equipment", "advantages", "Обладнання", preset="equipment"),
         S("benefits", "advantages", "Переваги", preset="benefits"),
         S("works", "gallery", "Роботи", "Галерея робіт", preset="works"), CONTACT),
        CtaRecipe("call", "Зателефонувати"), CtaRecipe("services", "Послуги"),
        "Додайте опис автосервісу", recommended_design="modern_motion",
    ),
    Template(
        "hotel", "Готель", "Готель",
        "Номери, послуги, зручності, умови проживання й бронювання.",
        "bed", "Hotel", ("hotel",), ("готел", "хостел", "мотел", "апартамент", "садиб", "hotel"),
        (HERO, S("about", "about", "Про готель"),
         S("rooms", "services", "Номери", preset="rooms", variant="cards"),
         S("services", "services", "Послуги", variant="list"), GALLERY,
         S("amenities", "advantages", "Зручності", preset="amenities"),
         S("conditions", "faq", "Умови", "Умови проживання", preset="conditions"),
         S("booking", "booking", "Бронювання", "Бронювання номера", preset="reservation"),
         CONTACT),
        CtaRecipe("booking", "Забронювати номер"), CtaRecipe("rooms", "Номери"),
        "Додайте опис готелю", booking_label="Забронювати телефоном",
        recommended_design="premium_dark",
    ),
    Template(
        "shop", "Магазин", "Магазин",
        "Категорії товарів, переваги, асортимент, фото й контакти.",
        "bag", "Store", ("shop",), ("магазин", "крамниц", "маркет", "бутік", "shop", "квіт"),
        (HERO, S("about", "about", "Про магазин"),
         S("categories", "services", "Категорії", "Категорії товарів", preset="categories",
           variant="grid"),
         S("benefits", "advantages", "Переваги", preset="benefits"),
         S("assortment", "menu", "Асортимент", preset="assortment", variant="columns"),
         GALLERY, CONTACT),
        CtaRecipe("categories", "Що в нас є"), CtaRecipe("contact", "Як знайти"),
        "Додайте опис магазину", recommended_design="editorial_minimal",
    ),
)}
assert tuple(TEMPLATES) == TEMPLATE_KEYS


def get_template(key: str) -> Template:
    return TEMPLATES[key]


def preset_placeholders(preset: Optional[str]) -> dict:
    return dict(PRESETS.get(preset or "", {}).get("placeholders", {}))


def preset_labels(preset: Optional[str]) -> dict:
    return dict(PRESETS.get(preset or "", {}).get("labels", {}))


def suggest_template(slug: Optional[str], name: Optional[str]) -> Optional[str]:
    """Template for a database category: by seeded slug, then by keywords of the name."""
    if slug:
        for template in TEMPLATES.values():
            if slug in template.db_slugs:
                return template.key
    text = " ".join(filter(None, [slug, name])).lower().replace("’", "'")
    words = re.findall(r"[\w']+", text)
    for template in TEMPLATES.values():
        if any(word.startswith(keyword) for word in words for keyword in template.keywords):
            return template.key
    return None


def suggest_for(slug: Optional[str], category_name: Optional[str],
                business_name: Optional[str]) -> Optional[str]:
    """Template for a business: by its category; without a matching category, by keywords
    of the business name ("Барбершоп Чуб" -> barbershop). None means "no good match"."""
    return suggest_template(slug, category_name) or suggest_template(None, business_name)
