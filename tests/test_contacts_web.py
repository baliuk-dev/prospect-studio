"""Contacts read from a parsed page and links to contact pages (no network)."""
from app.models.business import ContactType as T
from app.services.contacts.base import ContactMethod as M
from app.services.contacts.web import contact_page_links, contacts_from_page, same_site
from app.services.verification.page import parse_page

HOME = """<html><head><title>Кава на розі</title>
<script type="application/ld+json">{"@context": "https://schema.org", "@type": "CafeOrCoffeeShop",
 "name": "Кава на розі", "telephone": "+380 67 123 45 67", "email": "info@kava.ua",
 "sameAs": ["https://www.instagram.com/kava.lviv/", "https://www.facebook.com/kavalviv"],
 "contactPoint": {"@type": "ContactPoint", "telephone": "tel:+380509998877"},
 "author": {"@type": "Organization", "telephone": "+380 44 999 88 77", "email": "dev@studio.ua"}}
</script></head>
<body>
<a href="tel:+380501112233">050 111 22 33</a>
<a href="mailto:Sales@Kava.ua?subject=Hello">Пишіть нам</a>
<a href="https://t.me/kava_chat"><svg><path d="M0"/></svg></a>
<a href="https://www.facebook.com/sharer.php?u=https://kava.ua">Поділитися</a>
<a href="https://www.instagram.com/p/POST1/">Наш пост</a>
<a href="/kontakty/">Контакти</a> <a href="/about">Про нас</a> <a href="/menu">Меню</a>
<a href="https://other.ua/contacts">Контакти партнера</a> <a href="/price.pdf">Контакти PDF</a>
<p itemprop="telephone">(032) 255-12-34</p>
<span itemprop="email" content="team@kava.ua"></span>
<p>Або телефонуйте 093 777 66 55, пишіть hello@kava.ua. ЄДРПОУ 12345678</p>
</body></html>"""


def contacts(html, url="https://kava.ua/"):
    return contacts_from_page(parse_page(html.encode("utf-8")), url)


def test_page_parser_collects_contact_markup():
    page = parse_page(HOME.encode("utf-8"))
    assert page.tel_links == ["+380501112233"]
    assert page.mailto_links == ["Sales@Kava.ua?subject=Hello"]
    assert ("/kontakty/", "Контакти") in page.links
    assert ("https://t.me/kava_chat", "") in page.links
    assert len(page.jsonld) == 1
    assert page.microdata == [("telephone", "(032) 255-12-34"), ("email", "team@kava.ua")]


def test_contacts_from_page_in_priority_order():
    found = contacts(HOME)
    assert [(c.type, c.normalized, c.method) for c in found] == [
        (T.PHONE, "+380671234567", M.STRUCTURED),
        (T.EMAIL, "info@kava.ua", M.STRUCTURED),
        (T.INSTAGRAM, "https://www.instagram.com/kava.lviv", M.STRUCTURED),
        (T.FACEBOOK, "https://www.facebook.com/kavalviv", M.STRUCTURED),
        (T.PHONE, "+380509998877", M.STRUCTURED),     # contactPoint
        (T.PHONE, "+380322551234", M.STRUCTURED),     # microdata
        (T.EMAIL, "team@kava.ua", M.STRUCTURED),
        (T.PHONE, "+380501112233", M.TEL),
        (T.EMAIL, "sales@kava.ua", M.MAILTO),
        (T.TELEGRAM, "https://t.me/kava_chat", M.LINK),
        (T.PHONE, "+380937776655", M.TEXT),
        (T.EMAIL, "hello@kava.ua", M.TEXT),
    ]
    first = found[0]
    assert first.source == "website" and first.source_url == "https://kava.ua/"
    assert first.raw == "+380 67 123 45 67"


def test_author_share_and_post_links_are_not_business_contacts():
    values = {c.normalized for c in contacts(HOME)}
    assert "+380449998877" not in values and "dev@studio.ua" not in values
    assert not any("sharer" in v or "/p/" in v for v in values)


def test_same_value_from_several_places_is_kept_once():
    html = """<a href="tel:0671234567">067 123 45 67</a> <p>Тел. 067 123 45 67</p>"""
    found = contacts(html)
    assert [(c.normalized, c.method) for c in found] == [("+380671234567", M.TEL)]


def test_broken_jsonld_is_read_as_text():
    html = """<script type="application/ld+json">{"telephone": "+380671234567", }</script>"""
    assert [(c.normalized, c.method) for c in contacts(html)] == [("+380671234567", M.STRUCTURED)]


def test_no_contacts_means_nothing_invented():
    assert contacts("<html><body><p>Ласкаво просимо!</p></body></html>") == []


def test_links_to_own_site_are_not_profiles():
    html = """<base href="https://kava.ua/uk/"><a href="instagram">Інстаграм сторінка</a>"""
    assert contacts(html) == []


def test_contact_page_links():
    page = parse_page(HOME.encode("utf-8"))
    assert contact_page_links(page, "https://kava.ua/", 5) == [
        "https://kava.ua/kontakty/", "https://kava.ua/about",
    ]
    assert contact_page_links(page, "https://kava.ua/", 1) == ["https://kava.ua/kontakty/"]
    assert contact_page_links(page, "https://kava.ua/", 0) == []


def test_contact_page_links_skip_current_page_and_duplicates():
    html = """<a href="/contacts">Contacts</a><a href="/contacts/#map">Карта</a>
              <a href="https://www.kava.ua/contacts?">Контакти</a>"""
    page = parse_page(html.encode("utf-8"))
    assert contact_page_links(page, "https://kava.ua/contacts", 5) == []


def test_same_site():
    assert same_site("https://www.kava.ua/x", "kava.ua")
    assert same_site("http://kava.ua", "kava.ua")
    assert not same_site("https://shop.kava.ua/", "kava.ua")
    assert not same_site("https://instagram.com/kava", "kava.ua")
    assert not same_site("ftp://kava.ua/", "kava.ua")


def test_unclosed_links_are_kept():
    page = parse_page(b'<a href="/kontakty">Kontakty <a href="https://t.me/kava_chat">TG</a>')
    assert [href for href, _ in page.links] == ["/kontakty", "https://t.me/kava_chat"]
