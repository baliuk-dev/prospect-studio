"""Test content for clinic-pure: a fictional private clinic with EVERY field of every section
filled (the check that each field the editor offers is really shown on the page). Test data
only: the app never invents content for a client's demo.
"""
import copy

MARK = "ҐґЄєІіЇї ₴"          # Ukrainian letters + hryvnia, must survive every mode

BUSINESS = {
    "name": "Клініка «Ясен»", "category": "medical_center", "city": "Львів", "region": "Львівська область",
    "address": "вул. Генерала Чупринки, 42", "phones": ["+380322345678", "+380671234500"],
    "emails": ["care@yasen.example"],
    "socials": [{"platform": "instagram", "url": "https://instagram.com/yasen.example", "label": "@yasen.clinic"},
                {"platform": "viber", "url": "viber://chat?number=%2B380671234500", "label": ""}],
    "website": "", "hours": [{"days": "Пн–Пт", "time": "08:00–20:00"}, {"days": "Сб", "time": "09:00–16:00"},
                              {"days": "Нд", "time": "вихідний"}],
    "hours_source": "Google", "facts": [], "lat": 49.8337, "lon": 23.9997,
}

SECTIONS = [
    {"slot": "hero", "type": "hero", "variant": "clinic", "title": "Головна", "content": {
        "eyebrow": "Приватна клініка · Львів", "title": "Медицина, у якій є час вислухати",
        "subtitle": f"Діагностика, лікування й супровід в одному місці: від першої консультації до результату. {MARK}",
        "image": 1, "primary": {"kind": "section", "label": "Записатися на консультацію", "target": "appointment"},
        "secondary": {"kind": "call", "label": "Зателефонувати", "target": ""}, "show_facts": True}},
    {"slot": "care", "type": "advantages", "variant": "bento", "title": "Переваги", "content": {
        "heading": "Чому пацієнти повертаються", "lede": "Спокій, точність і зрозумілий план лікування.",
        "items": [{"title": "Один лікар веде вас від початку", "text": "Без пересилань між кабінетами: ваш лікар знає всю історію.", "icon": "stethoscope"},
                  {"title": "Діагностика за один візит", "text": "Аналізи, УЗД та консультація — в один день.", "icon": "pulse"},
                  {"title": "Прозорі ціни", "text": "Вартість узгоджуємо до початку лікування.", "icon": "tag"},
                  {"title": "Безпека", "text": "Одноразові інструменти й стерилізація класу B.", "icon": "shield"}]}},
    {"slot": "services", "type": "services", "variant": "directions", "title": "Напрями", "content": {
        "heading": "Напрями лікування", "lede": "Оберіть напрям — розповімо, як проходить прийом.",
        "items": [{"title": "Терапія", "text": "Огляд, план обстежень і лікування для дорослих.", "price": "від 800 ₴",
                   "duration": "40 хв", "icon": "stethoscope", "image": 2},
                  {"title": "Кардіологія", "text": "ЕКГ, холтер і консультація кардіолога.", "price": "від 1 100 ₴",
                   "duration": "60 хв", "icon": "heart", "image": 3},
                  {"title": "Стоматологія", "text": "Профілактика, лікування й естетика усмішки.", "price": "від 950 ₴",
                   "duration": "50 хв", "icon": "tooth", "image": None}]}},
    {"slot": "doctors", "type": "team", "variant": "profiles", "title": "Лікарі", "content": {
        "heading": "Лікарі, яким довіряють", "lede": "Досвід, що підтверджений практикою.",
        "members": [{"name": "Олена Коваль", "role": "Терапевтка", "bio": "15 років практики, сімейна медицина.", "photo": 4},
                    {"name": "Андрій Мельник", "role": "Кардіолог", "bio": "Функціональна діагностика серця.", "photo": 5},
                    {"name": "Ірина Бойко", "role": "Стоматологиня", "bio": "Естетична реставрація.", "photo": 6},
                    {"name": "Тарас Гнатюк", "role": "Хірург", "bio": "", "photo": None}]}},
    {"slot": "technology", "type": "services", "variant": "technology", "title": "Технології", "content": {
        "heading": "Обладнання, що бачить більше", "lede": "Сучасна діагностика без черг.",
        "items": [{"title": "УЗД експертного класу", "text": "Чітке зображення для точного діагнозу.", "price": "",
                   "duration": "20 хв", "icon": "gauge", "image": 7},
                  {"title": "Цифровий рентген", "text": "Мінімальне навантаження на організм.", "price": "450 ₴",
                   "duration": "", "icon": "spark", "image": 8}]}},
    {"slot": "journey", "type": "advantages", "variant": "steps", "title": "Етапи візиту", "content": {
        "heading": "Як проходить візит", "lede": "Чотири кроки від запису до результату.",
        "items": [{"title": "Запис", "text": "Телефоном або в месенджері — у зручний час.", "icon": "calendar"},
                  {"title": "Консультація", "text": "Лікар вислухає й огляне.", "icon": "chat"},
                  {"title": "Діагностика", "text": "Обстеження в клініці в той самий день.", "icon": "pulse"},
                  {"title": "План лікування", "text": "Письмові рекомендації та супровід.", "icon": "check"}]}},
    {"slot": "consult", "type": "cta", "variant": "band", "title": "Консультація", "content": {
        "heading": "Перша консультація — без поспіху", "text": "Розкажіть, що турбує, — підберемо лікаря й час.",
        "primary": {"kind": "call", "label": "Записатися телефоном", "target": ""},
        "secondary": {"kind": "messenger", "label": "Написати нам", "target": ""}}},
    {"slot": "reviews", "type": "testimonials", "variant": "slider", "title": "Відгуки", "content": {
        "heading": "Що кажуть пацієнти", "lede": "Справжні відгуки з дозволу авторів.",
        "items": [{"quote": "Уперше лікар пояснив усе спокійно й зрозуміло.", "author": "Марія С.", "source": "Google"},
                  {"quote": "Обстеження за один ранок — і вже є план.", "author": "Віктор Л.", "source": "Facebook"},
                  {"quote": "Дуже уважний персонал.", "author": "Наталія Р.", "source": "Google"}]}},
    {"slot": "faq", "type": "faq", "variant": "accordion", "title": "Питання", "content": {
        "heading": "Часті запитання", "lede": "Коротко про важливе перед візитом.",
        "items": [{"question": "Чи потрібне направлення?", "answer": "Ні, можна записатися напряму.\n\nДля аналізів — приходьте натщесерце."},
                  {"question": "Чи можна оплатити карткою?", "answer": "Так, приймаємо картки й безготівковий розрахунок."}]}},
    {"slot": "appointment", "type": "booking", "variant": "consultation", "title": "Запис", "content": {
        "heading": "Запишіться на зручний час", "lede": "Адміністратор підтвердить запис протягом 15 хвилин.",
        "primary": {"kind": "call", "label": "Записатися дзвінком", "target": ""},
        "secondary": {"kind": "email", "label": "Написати на e-mail", "target": ""},
        "note": "Візьміть із собою попередні обстеження.\nСкасувати запис можна за 2 години."}},
    {"slot": "contacts", "type": "contact", "variant": "clinic", "title": "Контакти", "content": {
        "heading": "Як нас знайти", "lede": "Чекаємо щодня, крім неділі.", "show_hours": True, "show_map": True,
        "show_socials": True, "note": "Безкоштовне паркування біля входу."}},
    {"slot": "about", "type": "about", "variant": "story", "title": "Про клініку", "content": {
        "heading": "Клініка, створена лікарями", "lede": "Ми відкрилися, щоб лікувати так, як хотіли б лікуватися самі.",
        "body": "Ясен — це команда лікарів, що працює разом понад десять років.\n\nМи віримо в доказову медицину й чесну розмову.",
        "image": 9, "image_2": 10, "facts": [{"label": "Років досвіду", "value": "12"}, {"label": "Пацієнтів на рік", "value": "8 000"}]}},
    {"slot": "interior", "type": "gallery", "variant": "mosaic", "title": "Простір", "content": {
        "heading": "Простір клініки", "lede": "Світлі кабінети й тиша.",
        "images": [{"image": 11, "caption": "Рецепція", "alt": "Світла рецепція клініки"},
                   {"image": 12, "caption": "Кабінет УЗД", "alt": "Кабінет ультразвукової діагностики"},
                   {"image": 13, "caption": "", "alt": "Зона очікування"}]}},
    {"slot": "route", "type": "location", "variant": "route", "title": "Як дістатися", "content": {
        "heading": "Дорога до клініки", "lede": "Поруч із парком, зупинка трамваю за 2 хвилини.",
        "directions": "Трамвай № 6 до зупинки «Чупринки».", "image": 14, "show_map": True}},
]

ASSET_IDS = tuple(range(1, 15))
IMAGE_KEYS = ("image", "image_2", "photo")


def spec(ref: dict, **over) -> dict:
    """A complete v2 spec of clinic-pure pinned to `ref` ({template, version, package_hash})."""
    sections = []
    for order, s in enumerate(copy.deepcopy(SECTIONS), start=1):
        sections.append({"id": s["slot"], "visible": True, "in_nav": s["type"] not in ("hero", "cta"), "order": order, **s})
    data = {
        "schema_version": 2, "library": dict(ref),
        "meta": {"title": "Клініка «Ясен», Львів", "description": f"Приватна клініка у Львові. {MARK}",
                 "language": "uk", "generator": "tests", "show_demo_note": True},
        "business": copy.deepcopy(BUSINESS), "category": "medical_center",
        "theme": {"palette": "pure", "colors": {"background": "#ffffff", "surface": "#f1f6fb", "text": "#0e1b2a",
                                                "muted": "#566475", "accent": "#2f6bd8", "accent_2": "#9fd3e6",
                                                "line": "#e1e8f0"}, "extra": {}},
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
    """A stand-in for a client's photo (abstract cool daylight, JPEG): test data only."""
    import io
    import random

    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(1000 + index)
    hues = [(206, 222, 236), (226, 236, 243), (190, 210, 226), (236, 240, 244)]
    img = Image.new("RGB", (width, height), hues[index % len(hues)])
    draw = ImageDraw.Draw(img)
    for _ in range(22):
        x, y, r = rnd.randint(0, width), rnd.randint(0, height), rnd.randint(40, 220)
        tone = rnd.randint(150, 250)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(tone - rnd.randint(30, 80), tone - rnd.randint(0, 30), tone))
    img = img.filter(ImageFilter.GaussianBlur(34))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()


if __name__ == "__main__":       # python -m tests.clinic_data <ref json> <ids json>  (browser harness)
    import json
    import sys
    ref, ids = json.loads(sys.argv[1]), {int(k): v for k, v in json.loads(sys.argv[2]).items()}
    sys.stdout.write(json.dumps(remap(spec(ref), ids), ensure_ascii=False))
