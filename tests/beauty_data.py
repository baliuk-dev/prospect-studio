"""Test content for beauty-spa: a fictional beauty studio with EVERY field of every section filled
(the check that each field the editor offers is really shown on the page). Test data only: the app
never invents content for a client's demo.
"""
import copy

MARK = "ҐґЄєІіЇї ₴ ʼ"          # Ukrainian letters, hryvnia and the letter apostrophe: must survive every mode

BUSINESS = {
    "name": "Студія краси «Мальва»", "category": "beauty_salon", "city": "Київ", "region": "Київ",
    "address": "вул. Ярославів Вал, 14", "phones": ["+380442345678", "+380671112233"],
    "emails": ["hello@malva.example"],
    "socials": [{"platform": "instagram", "url": "https://instagram.com/malva.example", "label": "@malva.studio"},
                {"platform": "telegram", "url": "https://t.me/malva_example", "label": ""}],
    "website": "", "hours": [{"days": "Пн–Пт", "time": "09:00–21:00"}, {"days": "Сб–Нд", "time": "10:00–19:00"}],
    "hours_source": "Google", "facts": [], "lat": 50.4512, "lon": 30.5137,
}

SECTIONS = [
    {"slot": "hero", "type": "hero", "variant": "pebble", "title": "Головна", "content": {
        "eyebrow": "Студія краси · Київ", "title": "Час, який ви присвячуєте собі",
        "subtitle": f"Догляд за обличчям і тілом, манікюр і масаж у тиші старого Києва. {MARK}",
        "image": 1, "primary": {"kind": "section", "label": "Обрати процедуру", "target": "booking"},
        "secondary": {"kind": "call", "label": "Зателефонувати", "target": ""}, "show_facts": True}},
    {"slot": "services", "type": "services", "variant": "menu", "title": "Послуги", "content": {
        "heading": "Меню процедур", "lede": "Кожна процедура починається з розмови про ваш стан і побажання.",
        "items": [{"title": "Догляд за обличчям", "text": "Очищення, пілінг і зволоження за типом шкіри.", "price": "від 1 200 ₴",
                   "duration": "75 хв", "icon": "leaf", "image": 2},
                  {"title": "Масаж спини й шиї", "text": "Знімає напругу після довгого робочого дня.", "price": "900 ₴",
                   "duration": "50 хв", "icon": "heart", "image": 3},
                  {"title": "Манікюр із покриттям", "text": "Делікатна обробка й стійке покриття.", "price": "650 ₴",
                   "duration": "90 хв", "icon": "spark", "image": None}]}},
    {"slot": "principles", "type": "advantages", "variant": "principles", "title": "Чому ми", "content": {
        "heading": "Наші принципи", "lede": "Те, від чого ми не відступаємо в жодній процедурі.",
        "items": [{"title": "Професійна косметика", "text": "Лише сертифіковані засоби з відкритим складом.", "icon": "leaf"},
                  {"title": "Стерильність", "text": "Інструменти проходять стерилізацію класу B.", "icon": "shield"},
                  {"title": "Без поспіху", "text": "Між гостями — пів години на підготовку кабінету.", "icon": "clock"},
                  {"title": "Подарункові сертифікати", "text": "На будь-яку суму чи процедуру.", "icon": "gift"}]}},
    {"slot": "masters", "type": "team", "variant": "passepartout", "title": "Майстри", "content": {
        "heading": "Майстри студії", "lede": "Ті, кому ви довіряєте свій час.",
        "members": [{"name": "Софія Литвин", "role": "Косметологиня", "bio": "Доглядові процедури та чистки обличчя.", "photo": 4},
                    {"name": "Дарина Мороз", "role": "Масажистка", "bio": "Класичний і лімфодренажний масаж.", "photo": 5},
                    {"name": "Олеся Кравець", "role": "Майстриня манікюру", "bio": "Естетика без зайвого.", "photo": 6},
                    {"name": "Юлія Бондар", "role": "Бровістка", "bio": "", "photo": None}]}},
    {"slot": "gallery", "type": "gallery", "variant": "lookbook", "title": "Галерея", "content": {
        "heading": "Атмосфера студії", "lede": "Тепле світло, льон і тиша.",
        "images": [{"image": 7, "caption": "Кабінет догляду", "alt": "Світлий кабінет з кушеткою"},
                   {"image": 8, "caption": "Зона манікюру", "alt": "Столик для манікюру біля вікна"},
                   {"image": 9, "caption": "Деталі", "alt": "Рушники й свічка на полиці"},
                   {"image": 10, "caption": "", "alt": "Рецепція студії"},
                   {"image": 11, "caption": "Масажна кімната", "alt": "Масажна кімната з приглушеним світлом"},
                   {"image": 12, "caption": "Чайна пауза", "alt": "Трав'яний чай після процедури"}]}},
    {"slot": "reviews", "type": "testimonials", "variant": "single", "title": "Відгуки", "content": {
        "heading": "Слова гостей", "lede": "Справжні відгуки з дозволу авторів.",
        "items": [{"quote": "Найспокійніша година за весь тиждень. Шкіра сяє.", "author": "Ірина К.", "source": "Google"},
                  {"quote": "Уважні майстри й бездоганна чистота.", "author": "Олена П.", "source": "Instagram"},
                  {"quote": "Масаж, після якого хочеться жити повільніше.", "author": "Марта Д.", "source": "Google"}]}},
    {"slot": "booking", "type": "booking", "variant": "invitation", "title": "Запис", "content": {
        "heading": "Запишіться на свій ритуал", "lede": "Адміністраторка підтвердить час протягом 15 хвилин.",
        "primary": {"kind": "call", "label": "Записатися дзвінком", "target": ""},
        "secondary": {"kind": "messenger", "label": "Написати в Telegram", "target": ""},
        "note": "Будь ласка, попередьте про скасування за 3 години.\nПриходьте за 10 хвилин до початку."}},
    {"slot": "contacts", "type": "contact", "variant": "topo", "title": "Контакти", "content": {
        "heading": "Як нас знайти", "lede": "Подвір'я з липами, другий поверх.", "show_hours": True, "show_map": True,
        "show_socials": True, "note": "Вхід з подвір'я, дзвінок «Мальва»."}},
    {"slot": "about", "type": "about", "variant": "philosophy", "title": "Про салон", "content": {
        "heading": "Студія, де не поспішають", "lede": "Ми створили простір, у якому краса — це відпочинок.",
        "body": "Мальва відкрилася у 2019 році в тихому дворі на Ярославовому Валу.\n\nМи працюємо лише за записом, щоб кожна гостя мала увесь час для себе.",
        "image": 13, "image_2": 14, "facts": [{"label": "Років поруч", "value": "6"}, {"label": "Майстрів", "value": "4"}]}},
    {"slot": "prices", "type": "pricing", "variant": "card", "title": "Прайс", "content": {
        "heading": "Ціни", "lede": "Актуальні ціни на основні процедури.",
        "items": [{"group": "Обличчя", "name": "Чистка обличчя", "price": "1 400 ₴", "duration": "90 хв", "note": "з масажем"},
                  {"group": "Обличчя", "name": "Пілінг", "price": "1 100 ₴", "duration": "", "note": ""},
                  {"group": "Руки", "name": "Манікюр без покриття", "price": "450 ₴", "duration": "60 хв", "note": ""}],
        "note": "Остаточну вартість узгоджуємо до початку процедури."}},
    {"slot": "faq", "type": "faq", "variant": "accordion", "title": "Питання", "content": {
        "heading": "Часті запитання", "lede": "Коротко про важливе перед візитом.",
        "items": [{"question": "Чи можна прийти без запису?", "answer": "Ми працюємо лише за записом.\n\nТелефонуйте — знайдемо час."},
                  {"question": "Чи є подарункові сертифікати?", "answer": "Так, на будь-яку суму."}]}},
]

ASSET_IDS = tuple(range(1, 15))
IMAGE_KEYS = ("image", "image_2", "photo")


def spec(ref: dict, **over) -> dict:
    """A complete v2 spec of beauty-spa pinned to `ref` ({template, version, package_hash})."""
    sections = []
    for order, s in enumerate(copy.deepcopy(SECTIONS), start=1):
        sections.append({"id": s["slot"], "visible": True, "in_nav": s["type"] not in ("hero", "cta"), "order": order, **s})
    data = {
        "schema_version": 2, "library": dict(ref),
        "meta": {"title": "Студія краси «Мальва», Київ", "description": f"Студія краси в центрі Києва. {MARK}",
                 "language": "uk", "generator": "tests", "show_demo_note": True},
        "business": copy.deepcopy(BUSINESS), "category": "beauty_salon",
        "theme": {"palette": "linen", "colors": {"background": "#f8f3ec", "surface": "#efe5d8", "text": "#2c2420",
                                                 "muted": "#685a51", "accent": "#94573c", "accent_2": "#d8c3a8",
                                                 "line": "#e3d7c7"}, "extra": {}},
        "motion": {"enabled": True, "intensity": "subtle"},
        "scene": {"enabled": False, "quality": "auto", "params": {}},
        "responsive": {"mobile_menu": "drawer", "call_bar": True, "mobile_columns": 1, "reduce_decor": True},
        "sections": sections,
    }
    data.update(over)
    return data


def remap(data: dict, ids: dict) -> dict:
    """Replace the test image ids 1..14 by real asset ids (uploaded in a browser run)."""
    def walk(node):
        if isinstance(node, dict):
            return {k: (ids.get(v, v) if k in IMAGE_KEYS else walk(v)) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(data)


def photo(index: int, width: int = 1200, height: int = 900) -> bytes:
    """A stand-in for a client's photo (abstract warm daylight, JPEG): test data only."""
    import io
    import random

    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(2000 + index)
    hues = [(232, 214, 196), (214, 196, 178), (226, 206, 200), (206, 210, 190)]
    img = Image.new("RGB", (width, height), hues[index % len(hues)])
    draw = ImageDraw.Draw(img)
    for _ in range(22):
        x, y, r = rnd.randint(0, width), rnd.randint(0, height), rnd.randint(40, 240)
        tone = rnd.randint(150, 245)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(tone, tone - rnd.randint(10, 40), tone - rnd.randint(25, 70)))
    img = img.filter(ImageFilter.GaussianBlur(34))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()


if __name__ == "__main__":       # python -m tests.beauty_data <ref json> <ids json>  (browser harness)
    import json
    import sys
    ref, ids = json.loads(sys.argv[1]), {int(k): v for k, v in json.loads(sys.argv[2]).items()}
    sys.stdout.write(json.dumps(remap(spec(ref), ids), ensure_ascii=False))
