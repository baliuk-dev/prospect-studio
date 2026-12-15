"""Test content for noir-cinema: a fictional restaurant with EVERY field of every section filled
(the check that each field the editor offers is really shown on the page). Test data only:
the app never invents content for a client's demo.
"""
import copy

MARK = "ҐґЄєІіЇї ₴"          # Ukrainian letters + hryvnia, must survive every mode

BUSINESS = {
    "name": "Сінематека «Люм'єр»", "category": "restaurant", "city": "Київ", "region": "Київська область",
    "address": "вул. Ярославів Вал, 14", "phones": ["+380441234567", "+380671112233"],
    "emails": ["hello@lumiere.example"],
    "socials": [{"platform": "instagram", "url": "https://instagram.com/lumiere.example", "label": "@lumiere"},
                {"platform": "telegram", "url": "https://t.me/lumiere_example", "label": ""}],
    "website": "", "hours": [{"days": "Пн–Чт", "time": "12:00–23:00"}, {"days": "Пт–Нд", "time": "12:00–01:00"}],
    "hours_source": "Google", "facts": [], "lat": 50.4501, "lon": 30.5134,
}

SECTIONS = [
    {"slot": "hero", "type": "hero", "variant": "premiere", "title": "Головна", "content": {
        "eyebrow": "Київ · з 1999 року", "title": "Сінематека «Люм'єр»",
        "subtitle": f"Вечеря як прем'єра: авторська кухня, вінілові саундтреки й найкращий столик у залі. {MARK}",
        "image": 1, "primary": {"kind": "section", "label": "Забронювати столик", "target": "ticket"},
        "secondary": {"kind": "call", "label": "Зателефонувати", "target": ""}, "show_facts": True}},
    {"slot": "story", "type": "about", "variant": "scene", "title": "Історія", "content": {
        "heading": "Ресторан, що виріс із кінозалу", "lede": "Колишня проекційна стала кухнею, а зал — сценою для вечері.",
        "body": "Ми відкрилися в будівлі старого кінотеатру.\n\nКожна страва має свою сцену: вступ, кульмінацію і фінал.",
        "image": 2, "image_2": 3, "facts": [{"label": "Рік відкриття", "value": "1999"}, {"label": "Місць у залі", "value": "48"}]}},
    {"slot": "programme", "type": "menu", "variant": "programme", "title": "Меню", "content": {
        "heading": "Програма вечора", "lede": "Сезонне меню змінюється разом із афішею.",
        "items": [
            {"group": "Перший акт", "name": "Тартар з яловичини", "description": "Жовток, каперси, гірчичне зерно.",
             "price": "320 ₴", "tag": "прем'єра", "image": 4},
            {"group": "Перший акт", "name": "Буратта з печеними томатами", "description": "", "price": "280 ₴", "tag": "", "image": None},
            {"group": "Кульмінація", "name": "Качина грудка", "description": "Вишневий соус, печений буряк.",
             "price": "540 ₴", "tag": "", "image": None},
            {"group": "Фінал", "name": "Тірамісу «Нуар»", "description": "Еспресо, маскарпоне, какао.", "price": "190 ₴",
             "tag": "", "image": None}],
        "note": "Ціни в гривнях. Повідомте офіціанта про алергії."}},
    {"slot": "reel", "type": "gallery", "variant": "reel", "title": "Галерея", "content": {
        "heading": "Кадри вечора", "lede": "Зал, кухня і гості — без постановки.",
        "images": [{"image": 5, "caption": "Зал перед сеансом", "alt": "Зал ресторану з червоними кріслами"},
                   {"image": 6, "caption": "Кухня", "alt": "Шеф подає страву"},
                   {"image": 7, "caption": "", "alt": "Келихи на барній стійці"}]}},
    {"slot": "critics", "type": "testimonials", "variant": "critics", "title": "Відгуки", "content": {
        "heading": "Рецензії гостей", "lede": "Що пишуть після вечері.",
        "items": [{"quote": "Найкінематографічніша вечеря в місті.", "author": "Олена К.", "source": "Google"},
                  {"quote": "Тартар — окремий жанр.", "author": "Тарас П.", "source": "Instagram"}]}},
    {"slot": "ticket", "type": "booking", "variant": "ticket", "title": "Бронювання", "content": {
        "heading": "Ваш квиток на вечір", "lede": "Забронюйте столик дзвінком або в месенджері.",
        "primary": {"kind": "call", "label": "Забронювати дзвінком", "target": ""},
        "secondary": {"kind": "messenger", "label": "", "target": ""},
        "note": "Бронь тримаємо 15 хвилин.\nДля компаній від 8 гостей — передоплата."}},
    {"slot": "credits", "type": "contact", "variant": "credits", "title": "Контакти", "content": {
        "heading": "Фінальні титри", "lede": "Чекаємо щовечора.", "show_hours": True, "show_map": True,
        "show_socials": True, "note": "Вхід з боку двору, під неоновою вивіскою."}},
    {"slot": "questions", "type": "faq", "variant": "intertitles", "title": "Питання", "content": {
        "heading": "Інтертитри", "lede": "Коротко про важливе.",
        "items": [{"question": "Чи є дитяче меню?", "answer": "Так, на запит.\n\nА ще — розмальовки."},
                  {"question": "Можна з тваринами?", "answer": "Так, на терасі."}]}},
    {"slot": "location", "type": "location", "variant": "map_frame", "title": "Як дістатися", "content": {
        "heading": "Як нас знайти", "lede": "Центр міста, поруч із метро.",
        "directions": "Метро «Золоті ворота», 3 хвилини пішки.", "image": 8, "show_map": True}},
]

ASSET_IDS = (1, 2, 3, 4, 5, 6, 7, 8)


def spec(ref: dict, **over) -> dict:
    """A complete v2 spec of noir-cinema pinned to `ref` ({template, version, package_hash})."""
    sections = []
    for order, s in enumerate(copy.deepcopy(SECTIONS), start=1):
        sections.append({"id": s["slot"], "visible": True, "in_nav": s["type"] != "hero", "order": order, **s})
    data = {
        "schema_version": 2, "library": dict(ref),
        "meta": {"title": "Сінематека «Люм'єр», Київ", "description": f"Ресторан у старому кінотеатрі. {MARK}",
                 "language": "uk", "generator": "tests", "show_demo_note": True},
        "business": copy.deepcopy(BUSINESS), "category": "restaurant",
        "theme": {"palette": "ember", "colors": {"background": "#0b0908", "surface": "#16110e", "text": "#f1e8dc",
                                                 "muted": "#a6978a", "accent": "#e2a85c", "accent_2": "#8e2f1d",
                                                 "line": "#2d241d"}, "extra": {}},
        "motion": {"enabled": True, "intensity": "normal"},
        "scene": {"enabled": True, "quality": "auto", "params": {}},
        "responsive": {"mobile_menu": "drawer", "call_bar": True, "mobile_columns": 1, "reduce_decor": True},
        "sections": sections,
    }
    data.update(over)
    return data


def remap(data: dict, ids: dict) -> dict:
    """Replace the test image ids 1..8 by real asset ids (uploaded in a browser run)."""
    def walk(node):
        if isinstance(node, dict):
            return {k: (ids.get(v, v) if k == "image" or k == "image_2" else walk(v)) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(data)


def photo(index: int, width: int = 1200, height: int = 900) -> bytes:
    """A stand-in for a client's photo (abstract warm light, JPEG): test data only."""
    import io
    import random

    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(index)
    hues = [(70, 30, 20), (40, 22, 18), (90, 50, 25), (30, 30, 34)]
    img = Image.new("RGB", (width, height), hues[index % len(hues)])
    draw = ImageDraw.Draw(img)
    for _ in range(26):
        x, y, r = rnd.randint(0, width), rnd.randint(0, height), rnd.randint(30, 160)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(rnd.randint(150, 255), rnd.randint(90, 190), rnd.randint(40, 110)))
    img = img.filter(ImageFilter.GaussianBlur(28))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82)
    return out.getvalue()


if __name__ == "__main__":       # python -m tests.noir_data <ref json> <ids json>  (browser harness)
    import json
    import sys
    ref, ids = json.loads(sys.argv[1]), {int(k): v for k, v in json.loads(sys.argv[2]).items()}
    sys.stdout.write(json.dumps(remap(spec(ref), ids), ensure_ascii=False))
