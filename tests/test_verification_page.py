from app.services.verification.matching import BusinessFacts, match_page
from app.services.verification.page import decode_body, extract_phones, parse_page

HTML = """<!doctype html><html><head>
<title>Кава на розі — кав'ярня</title>
<meta name="description" content="Найкраща кава у Вінниці">
<meta property="og:site_name" content="Kava na Rozi">
<script>var phone = "+380 99 999 99 99";</script>
<style>.x{}</style>
<script type="application/ld+json">{"telephone": "+380 67 123 45 67",
 "address": {"streetAddress": "вулиця Соборна, 15"}}</script>
</head><body>
<h1>Кава на розі</h1><p>Чекаємо вас щодня</p>
<a href="tel:+380441234567">Подзвонити</a>
<p>м. Вінниця, вул. Соборна, 15</p>
</body></html>"""


def test_parse_page_reads_title_meta_text_and_structured_data():
    page = parse_page(HTML.encode("utf-8"), "utf-8")
    assert page.title == "Кава на розі — кав'ярня"
    assert page.description == "Найкраща кава у Вінниці"
    assert page.site_name == "Kava na Rozi"
    assert "Чекаємо вас щодня" in page.text
    assert "var phone" not in page.text  # scripts are skipped
    assert page.phones == {"+380671234567", "+380441234567"}
    assert page.snippet().startswith("Кава на розі")


def test_decode_windows_1251_from_meta_and_fallback():
    body = '<meta charset="windows-1251"><title>Аптека</title>'.encode("cp1251")
    assert "Аптека" in decode_body(body)
    assert "Аптека" in decode_body("<title>Аптека</title>".encode("cp1251"))
    assert "Аптека" in decode_body("Аптека".encode("cp1251"), "windows-1251")
    assert decode_body(b"plain", "no-such-charset") == "plain"


def test_broken_html_does_not_raise():
    page = parse_page(b"<html><title>X</titl<<<>>><p>\xff\xfe broken")
    assert page.title.startswith("X") or page.title == ""


def test_extract_phones_formats():
    text = "Тел: (067) 123-45-67, 044 123 45 67; +38 050 111 22 33. Код 12345678901234567890"
    assert extract_phones(text) == {"+380671234567", "+380441234567", "+380501112233"}


def facts(**kwargs):
    base = dict(business_id=1, name="Кава на розі", city="Вінниця",
                address="вулиця Соборна, 15", phones=("+380671234567",))
    base.update(kwargs)
    return BusinessFacts(**base)


def test_match_page_all_signals():
    page = parse_page(HTML.encode("utf-8"))
    assert match_page(facts(), page) == {"name": True, "phone": True, "address": True,
                                         "city": True}


def test_match_page_latin_and_joined_name():
    page = parse_page(b"<title>KAVANAROZI | coffee</title><p>Kyiv</p>")
    assert match_page(facts(city=None, address=None, phones=()), page) == {
        "name": True, "phone": None, "address": None, "city": None}
    page = parse_page(b"<h1>Kava na rozi</h1>")
    assert match_page(facts(), page)["name"] is True


def test_match_page_negative():
    page = parse_page("<title>Інший заклад</title><p>вул. Соборна, 7, Київ</p>".encode())
    result = match_page(facts(), page)
    assert result == {"name": False, "phone": False, "address": False, "city": False}


def test_short_name_needs_exact_phrase():
    page = parse_page("<p>Ми не кафе</p>".encode())
    assert match_page(facts(name="Ок", phones=(), address=None, city=None), page)["name"] is False


def test_address_without_house_number_is_not_compared():
    page = parse_page("<p>Соборна</p>".encode())
    assert match_page(facts(address="вулиця Соборна"), page)["address"] is None

