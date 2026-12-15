"""Test content for aurora-glass: a fictional beauty salon & spa with EVERY field of every section
filled (the check that each field the editor offers is really shown on the page). Test data
only: the app never invents content for a client's demo.
"""
import copy

MARK = "ҐґЄєІіЇї ₴"          # Ukrainian letters + hryvnia, must survive every mode

BUSINESS = {
    "name": "Студія «Аура»", "category": "beauty_salon", "city": "Київ", "region": "Київ",
    "address": "вул. Ярославів Вал, 21", "phones": ["+380442345678", "+380671234599"],
    "emails": ["hello@aura.example"],
    "socials": [{"platform": "instagram", "url": "https://instagram.com/aura.example", "label": "@aura.studio"},
                {"platform": "telegram", "url": "https://t.me/aura_example", "label": ""}],
    "website": "", "hours": [{"days": "Пн–Пт", "time": "09:00–21:00"}, {"days": "Сб–Нд", "time": "10:00–19:00"}],
    "hours_source": "Google", "facts": [], "lat": 50.4501, "lon": 30.5134,
}

SECTIONS = [
    {"slot": "hero", "type": "hero", "variant": "aura", "title": "Головна", "content": {
        "eyebrow": "Салон краси й SPA · Київ", "title": "Час, коли світло належить вам",
        "subtitle": f"Догляд за обличчям і тілом, манікюр і масаж у тиші скла та аури. {MARK}",
        "image": 1, "primary": {"kind": "section", "label": "Записатися на ритуал", "target": "booking"},
        "secondary": {"kind": "call", "label": "Зателефонувати", "target": ""}, "show_facts": True}},
    {"slot": "rituals", "type": "services", "variant": "rituals", "title": "Ритуали", "content": {
        "heading": "Ритуали для обличчя й тіла", "lede": "Кожен ритуал — це пауза: тепло, аромат і уважні руки.",
        "items": [{"title": "Сяйво шкіри", "text": "Глибоке очищення, ензимний пілінг і зволожувальна маска.", "price": "1 400 ₴",
                   "duration": "75 хв", "icon": "spark", "image": 2},
                  {"title": "Скляний манікюр", "text": "Догляд за кутикулою й прозоре покриття з перламутром.", "price": "750 ₴",
                   "duration": "60 хв", "icon": "heart", "image": 3},
                  {"title": "Масаж «Тиша»", "text": "Повільний розслабляльний масаж з теплими оліями.", "price": "1 200 ₴",
                   "duration": "90 хв", "icon": "leaf", "image": None},
                  {"title": "Укладка", "text": "Миття, догляд і об'ємна укладка.", "price": "від 600 ₴",
                   "duration": "45 хв", "icon": "scissors", "image": 4}]}},
    {"slot": "masters", "type": "team", "variant": "masters", "title": "Майстри", "content": {
        "heading": "Руки, яким довіряють", "lede": "Майстри з досвідом і власним почерком.",
        "members": [{"name": "Софія Левченко", "role": "Косметологиня", "bio": "Доглядові ритуали й чутлива шкіра.", "photo": 5},
                    {"name": "Марта Гнатів", "role": "Майстриня манікюру", "bio": "Мінімалізм і бездоганна форма.", "photo": 6},
                    {"name": "Ірина Кравець", "role": "Масажистка", "bio": "Розслабляльний і лімфодренажний масаж.", "photo": 7},
                    {"name": "Олег Савчук", "role": "Стиліст", "bio": "", "photo": None}]}},
    {"slot": "gallery", "type": "gallery", "variant": "orbit", "title": "Галерея", "content": {
        "heading": "Простір, у якому легко дихати", "lede": "Світло, скло й природні матеріали.",
        "images": [{"image": 8, "caption": "Кабінет догляду", "alt": "Світлий кабінет догляду з креслом"},
                   {"image": 9, "caption": "Манікюрна зона", "alt": "Манікюрний стіл біля вікна"},
                   {"image": 10, "caption": "", "alt": "Зона відпочинку з чаєм"},
                   {"image": 11, "caption": "Рецепція", "alt": "Рецепція салону"}]}},
    {"slot": "prices", "type": "pricing", "variant": "glass", "title": "Ціни", "content": {
        "heading": "Прозорі ціни", "lede": "Вартість без прихованих доплат.",
        "items": [{"group": "Обличчя", "name": "Чистка обличчя", "price": "1 100 ₴", "duration": "60 хв", "note": "з маскою"},
                  {"group": "Обличчя", "name": "Пілінг", "price": "900 ₴", "duration": "40 хв", "note": ""},
                  {"group": "Нігті", "name": "Манікюр із покриттям", "price": "750 ₴", "duration": "60 хв", "note": ""},
                  {"group": "Нігті", "name": "Педикюр", "price": "950 ₴", "duration": "75 хв", "note": "SPA-ванночка"},
                  {"group": "Тіло", "name": "Масаж спини", "price": "700 ₴", "duration": "30 хв", "note": ""}],
        "note": "Подарункові сертифікати — на рецепції."}},
    {"slot": "reviews", "type": "testimonials", "variant": "glass", "title": "Відгуки", "content": {
        "heading": "Що кажуть гості", "lede": "Справжні відгуки з дозволу авторів.",
        "items": [{"quote": "Найспокійніша година за весь тиждень.", "author": "Олена В.", "source": "Google"},
                  {"quote": "Манікюр тримається три тижні, а атмосфера — неймовірна.", "author": "Дарина К.", "source": "Instagram"},
                  {"quote": "Уважні майстри й бездоганна чистота.", "author": "Ганна П.", "source": "Google"}]}},
    {"slot": "booking", "type": "booking", "variant": "halo", "title": "Запис", "content": {
        "heading": "Запишіться на свій ритуал", "lede": "Підберемо майстра й час — підтвердимо протягом 10 хвилин.",
        "primary": {"kind": "call", "label": "Записатися дзвінком", "target": ""},
        "secondary": {"kind": "messenger", "label": "Написати нам", "target": ""},
        "note": "Будь ласка, попередьте за 3 години, якщо плани зміняться.\nДля першого візиту приходьте на 10 хвилин раніше."}},
    {"slot": "contacts", "type": "contact", "variant": "aura", "title": "Контакти", "content": {
        "heading": "Як нас знайти", "lede": "У самому центрі, у тихому дворі.", "show_hours": True, "show_map": True,
        "show_socials": True, "note": "Вхід з двору, дзвінок «Аура»."}},
    {"slot": "story", "type": "about", "variant": "story", "title": "Про нас", "content": {
        "heading": "Салон, створений для тиші", "lede": "Ми відкрилися, щоб догляд був відпочинком, а не поспіхом.",
        "body": "Аура — це команда майстрів, які люблять свою справу.\n\nМи працюємо з професійною косметикою й стерильними інструментами.",
        "image": 12, "image_2": 13, "facts": [{"label": "Років поруч", "value": "7"}, {"label": "Ритуалів щомісяця", "value": "1 200"}]}},
    {"slot": "questions", "type": "faq", "variant": "glass", "title": "Питання", "content": {
        "heading": "Часті запитання", "lede": "Коротко про візит.",
        "items": [{"question": "Чи можна прийти без запису?", "answer": "Так, якщо є вільний майстер.\n\nАле краще записатися заздалегідь."},
                  {"question": "Чи є подарункові сертифікати?", "answer": "Так, на будь-яку суму чи ритуал."}]}},
    {"slot": "route", "type": "location", "variant": "route", "title": "Як дістатися", "content": {
        "heading": "Дорога до салону", "lede": "5 хвилин пішки від метро «Золоті ворота».",
        "directions": "Вийдіть на Ярославів Вал і поверніть у другий двір праворуч.", "image": 14, "show_map": True}},
]

ASSET_IDS = tuple(range(1, 15))
IMAGE_KEYS = ("image", "image_2", "photo")
PALETTE = {"background": "#f8f6fc", "surface": "#ffffff", "text": "#1d1733", "muted": "#5b5470",
           "accent": "#623ecc", "accent_2": "#58cfc0", "line": "#e5e0f0"}


def spec(ref: dict, **over) -> dict:
    """A complete v2 spec of aurora-glass pinned to `ref` ({template, version, package_hash})."""
    sections = []
    for order, s in enumerate(copy.deepcopy(SECTIONS), start=1):
        sections.append({"id": s["slot"], "visible": True, "in_nav": s["type"] not in ("hero", "cta"), "order": order, **s})
    data = {
        "schema_version": 2, "library": dict(ref),
        "meta": {"title": "Студія «Аура», Київ", "description": f"Салон краси й SPA у Києві. {MARK}",
                 "language": "uk", "generator": "tests", "show_demo_note": True},
        "business": copy.deepcopy(BUSINESS), "category": "beauty_salon",
        "theme": {"palette": "aurora", "colors": dict(PALETTE), "extra": {"aura": "#ffc4a8"}},
        "motion": {"enabled": True, "intensity": "normal"},
        "scene": {"enabled": True, "quality": "auto", "params": {}},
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


def photo(index: int, width: int = 1200, height: int = 1500) -> bytes:
    """A stand-in for a client's photo (abstract soft pastel light, JPEG): test data only."""
    import io
    import random

    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(2000 + index)
    hues = [(236, 226, 244), (246, 230, 226), (222, 240, 236), (240, 236, 230)]
    img = Image.new("RGB", (width, height), hues[index % len(hues)])
    draw = ImageDraw.Draw(img)
    for _ in range(20):
        x, y, r = rnd.randint(0, width), rnd.randint(0, height), rnd.randint(60, 260)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(rnd.randint(170, 250), rnd.randint(150, 230), rnd.randint(180, 250)))
    img = img.filter(ImageFilter.GaussianBlur(40))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()


if __name__ == "__main__":       # python -m tests.aurora_data <ref json> <ids json>  (browser harness)
    import json
    import sys
    ref, ids = json.loads(sys.argv[1]), {int(k): v for k, v in json.loads(sys.argv[2]).items()}
    sys.stdout.write(json.dumps(remap(spec(ref), ids), ensure_ascii=False))
