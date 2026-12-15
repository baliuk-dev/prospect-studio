"""Test content for aurora-glass 1.1.0: a fictional technology studio with EVERY field of every
section filled (the check that each field the editor offers is really shown on the page). Test
data only: the app never invents content for a client's demo. (1.0.0, the salon version, keeps
its own data in tests/aurora_data_1_0.py for its golden pages.)
"""
import copy

MARK = "ҐґЄєІіЇї ₴"          # Ukrainian letters + hryvnia, must survive every mode

BUSINESS = {
    "name": "Студія «Полярис»", "category": "tech_studio", "city": "Київ", "region": "Київ",
    "address": "вул. Набережно-Хрещатицька, 15", "phones": ["+380443334455", "+380671230011"],
    "emails": ["hello@polaris.example"],
    "socials": [{"platform": "linkedin", "url": "https://linkedin.com/company/polaris-example", "label": "Polaris Studio"},
                {"platform": "telegram", "url": "https://t.me/polaris_example", "label": ""}],
    "website": "", "hours": [{"days": "Пн–Пт", "time": "10:00–19:00"}],
    "hours_source": "Google", "facts": [], "lat": 50.4622, "lon": 30.5191,
}

SECTIONS = [
    {"slot": "hero", "type": "hero", "variant": "aura", "title": "Головна", "content": {
        "eyebrow": "Студія цифрових продуктів · Київ", "title": "Інтерфейси, що світяться зсередини",
        "subtitle": f"Проєктуємо й запускаємо вебпродукти, 3D-презентації та інтерфейси пристроїв — від ідеї до релізу. {MARK}",
        "image": 1, "primary": {"kind": "section", "label": "Обговорити проєкт", "target": "contact"},
        "secondary": {"kind": "section", "label": "Наші можливості", "target": "capabilities"}, "show_facts": True}},
    {"slot": "showcase", "type": "services", "variant": "showcase", "title": "Продукт і послуги", "content": {
        "heading": "Що ми створюємо", "lede": "Від першого прототипу до продукту, яким користуються щодня.",
        "items": [{"title": "Вебплатформи", "text": "Складні кабінети й SaaS з продуманою архітектурою інтерфейсу.", "price": "від 12 000 $",
                   "duration": "10–16 тижнів", "icon": "spark", "image": 2},
                  {"title": "3D-презентації продукту", "text": "Інтерактивні WebGL-сцени, що показують пристрій з усіх боків.", "price": "від 6 500 $",
                   "duration": "6 тижнів", "icon": "gauge", "image": 3},
                  {"title": "Дизайн-системи", "text": "Компоненти, токени й документація для команд розробки.", "price": "від 8 000 $",
                   "duration": "8 тижнів", "icon": "check", "image": None},
                  {"title": "Інтерфейси пристроїв", "text": "Екрани для розумної електроніки: від сенсорних панелей до застосунків.", "price": "за запитом",
                   "duration": "від 12 тижнів", "icon": "card", "image": 4}]}},
    {"slot": "advantages", "type": "advantages", "variant": "prism", "title": "Переваги", "content": {
        "heading": "Чому з нами спокійно", "lede": "Прозорий процес і результат, який можна виміряти.",
        "items": [{"title": "Одна команда від ідеї до релізу", "text": "Дизайнери, розробники й 3D-художники працюють разом.", "icon": "users"},
                  {"title": "Демо щотижня", "text": "Ви бачите живий прогрес, а не звіти.", "icon": "calendar"},
                  {"title": "Швидкість як вимога", "text": "Бюджет продуктивності закладаємо з першого дня.", "icon": "gauge"},
                  {"title": "Підтримка після запуску", "text": "Супроводжуємо продукт і після релізу.", "icon": "shield"}]}},
    {"slot": "capabilities", "type": "services", "variant": "console", "title": "Можливості", "content": {
        "heading": "Що ми вміємо", "lede": "Оберіть напрям — покажемо, як це працює.",
        "items": [{"title": "WebGL і 3D у браузері", "text": "Сцени на Three.js з автоматичним зниженням якості на слабких пристроях.",
                   "price": "", "duration": "60 кадрів/с", "icon": "spark", "image": 5},
                  {"title": "Анімація інтерфейсу", "text": "Рух, що пояснює, а не відволікає: від мікровзаємодій до переходів.",
                   "price": "", "duration": "", "icon": "pulse", "image": 6},
                  {"title": "Доступність", "text": "Клавіатура, контраст, екранні зчитувачі — перевіряємо до релізу.",
                   "price": "", "duration": "WCAG 2.2", "icon": "accessible", "image": None}]}},
    {"slot": "statement", "type": "cta", "variant": "beam", "title": "Заклик", "content": {
        "heading": "Світло, яке видно здалеку", "text": "Розкажіть про задачу — запропонуємо рішення за тиждень.",
        "primary": {"kind": "section", "label": "Розпочати проєкт", "target": "contact"},
        "secondary": {"kind": "call", "label": "Зателефонувати", "target": ""}}},
    {"slot": "gallery", "type": "gallery", "variant": "orbit", "title": "Галерея", "content": {
        "heading": "Проєкти у світлі", "lede": "Кадри з наших релізів.",
        "images": [{"image": 7, "caption": "Панель керування", "alt": "Темний інтерфейс аналітичної панелі"},
                   {"image": 8, "caption": "3D-конфігуратор", "alt": "Скляний пристрій у 3D-конфігураторі"},
                   {"image": 9, "caption": "", "alt": "Мобільний застосунок на екрані телефона"},
                   {"image": 10, "caption": "Студія", "alt": "Робочий простір студії"}]}},
    {"slot": "cases", "type": "testimonials", "variant": "cases", "title": "Кейси й відгуки", "content": {
        "heading": "Кейси й відгуки", "lede": "Справжні відгуки з дозволу авторів.",
        "items": [{"quote": "Після редизайну конверсія кабінету зросла, а підтримка отримує вдвічі менше запитань.", "author": "Ірина Мельник", "source": "Fintech-платформа"},
                  {"quote": "3D-презентація стала головним інструментом наших продажів на виставках.", "author": "Олег Ткач", "source": "Виробник електроніки"},
                  {"quote": "Команда, яка думає про продуктивність не менше, ніж про красу.", "author": "Анна Бойко", "source": "SaaS-стартап"}]}},
    {"slot": "faq", "type": "faq", "variant": "glass", "title": "Питання", "content": {
        "heading": "Часті запитання", "lede": "Коротко про співпрацю.",
        "items": [{"question": "З чого починається проєкт?", "answer": "З короткої зустрічі й оцінки.\n\nПісля неї — план і кошторис."},
                  {"question": "Чи працюєте ви з готовим продуктом?", "answer": "Так, проводимо аудит і покращуємо поступово."}]}},
    {"slot": "contact", "type": "booking", "variant": "halo", "title": "Співпраця", "content": {
        "heading": "Обговорімо ваш продукт", "lede": "Відповімо протягом робочого дня й запропонуємо час для зустрічі.",
        "primary": {"kind": "call", "label": "Зателефонувати", "target": ""},
        "secondary": {"kind": "email", "label": "Написати на пошту", "target": ""},
        "note": "Надішліть короткий опис задачі й бажані терміни.\nNDA підписуємо до першої зустрічі."}},
    {"slot": "contacts", "type": "contact", "variant": "aura", "title": "Контакти", "content": {
        "heading": "Як нас знайти", "lede": "Офіс на Подолі, біля річкового вокзалу.", "show_hours": True, "show_map": True,
        "show_socials": True, "note": "Зустрічі в офісі — за попереднім записом."}},
    {"slot": "story", "type": "about", "variant": "story", "title": "Про нас", "content": {
        "heading": "Студія, що працює зі світлом", "lede": "Ми поєднуємо інженерію й дизайн, щоб продукт був і красивим, і швидким.",
        "body": "Полярис — це команда дизайнерів, розробників і 3D-художників.\n\nМи працюємо з продуктовими компаніями з Європи та України.",
        "image": 11, "image_2": 12, "facts": [{"label": "Років на ринку", "value": "9"}, {"label": "Запущених продуктів", "value": "64"}]}},
    {"slot": "team", "type": "team", "variant": "crew", "title": "Команда", "content": {
        "heading": "Команда", "lede": "Люди, які ведуть ваш проєкт.",
        "members": [{"name": "Марія Левчук", "role": "Арт-директорка", "bio": "Візуальні системи й 3D.", "photo": 13},
                    {"name": "Денис Олійник", "role": "Технічний лідер", "bio": "Архітектура й продуктивність.", "photo": 14},
                    {"name": "Олена Руденко", "role": "Продакт-менеджерка", "bio": "Процес, терміни й комунікація.", "photo": None}]}},
    {"slot": "plans", "type": "pricing", "variant": "glass", "title": "Пакети й ціни", "content": {
        "heading": "Пакети й ціни", "lede": "Орієнтовна вартість — точну назвемо після оцінки.",
        "items": [{"group": "Дизайн", "name": "Аудит інтерфейсу", "price": "1 500 $", "duration": "2 тижні", "note": "з планом покращень"},
                  {"group": "Дизайн", "name": "Дизайн-система", "price": "від 8 000 $", "duration": "8 тижнів", "note": ""},
                  {"group": "Розробка", "name": "Лендинг з 3D", "price": "від 6 500 $", "duration": "6 тижнів", "note": ""},
                  {"group": "Підтримка", "name": "Супровід", "price": "від 1 200 $ / міс.", "duration": "", "note": "SLA за домовленістю"}],
        "note": "Ціни без ПДВ."}},
    {"slot": "route", "type": "location", "variant": "route", "title": "Як дістатися", "content": {
        "heading": "Дорога до офісу", "lede": "5 хвилин пішки від метро «Поштова площа».",
        "directions": "Вхід з набережної, 3 поверх, ліворуч від ліфта.", "image": 15, "show_map": True}},
]

ASSET_IDS = tuple(range(1, 16))
IMAGE_KEYS = ("image", "image_2", "photo")
PALETTE = {"background": "#070b15", "surface": "#0e1526", "text": "#eaf2f8", "muted": "#9aa9be",
           "accent": "#6cf0c0", "accent_2": "#8c6cff", "line": "#1c2740"}


def spec(ref: dict, **over) -> dict:
    """A complete v2 spec of aurora-glass 1.1.0 pinned to `ref` ({template, version, package_hash})."""
    sections = []
    for order, s in enumerate(copy.deepcopy(SECTIONS), start=1):
        sections.append({"id": s["slot"], "visible": True, "in_nav": s["type"] not in ("hero", "cta"), "order": order, **s})
    data = {
        "schema_version": 2, "library": dict(ref),
        "meta": {"title": "Студія «Полярис», Київ", "description": f"Студія цифрових продуктів у Києві. {MARK}",
                 "language": "uk", "generator": "tests", "show_demo_note": True},
        "business": copy.deepcopy(BUSINESS), "category": "tech_studio",
        "theme": {"palette": "borealis", "colors": dict(PALETTE), "extra": {"aura": "#2aa8ff"}},
        "motion": {"enabled": True, "intensity": "normal"},
        "scene": {"enabled": True, "quality": "auto", "params": {}},
        "responsive": {"mobile_menu": "drawer", "call_bar": True, "mobile_columns": 1, "reduce_decor": True},
        "sections": sections,
    }
    data.update(over)
    return data


def remap(data: dict, ids: dict) -> dict:
    """Replace the test image ids 1..15 by real asset ids (uploaded in a browser run)."""
    def walk(node):
        if isinstance(node, dict):
            return {k: (ids.get(v, v) if k in IMAGE_KEYS else walk(v)) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(data)


def photo(index: int, width: int = 1500, height: int = 1100) -> bytes:
    """A stand-in for a client's photo (abstract cool light on dark, JPEG): test data only."""
    import io
    import random

    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(3000 + index)
    hues = [(16, 20, 44), (10, 26, 40), (24, 16, 48), (12, 22, 36)]
    img = Image.new("RGB", (width, height), hues[index % len(hues)])
    draw = ImageDraw.Draw(img)
    for _ in range(18):
        x, y, r = rnd.randint(0, width), rnd.randint(0, height), rnd.randint(60, 300)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(rnd.randint(40, 140), rnd.randint(60, 200), rnd.randint(140, 255)))
    img = img.filter(ImageFilter.GaussianBlur(46))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()


if __name__ == "__main__":       # python -m tests.aurora_data <ref json> <ids json>  (browser harness)
    import json
    import sys
    ref, ids = json.loads(sys.argv[1]), {int(k): v for k, v in json.loads(sys.argv[2]).items()}
    sys.stdout.write(json.dumps(remap(spec(ref), ids), ensure_ascii=False))
