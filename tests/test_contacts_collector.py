"""Website contact collector with fake DNS and HTTP. Nothing here touches the network."""
import pytest

from app.models.business import ContactType as T
from app.services.contacts.collector import ContactCollector
from app.services.contacts.factory import build_collector
from app.services.verification import fetcher as F
from tests.verification_fakes import FakeResolver, FakeWeb, make_fetcher

HOME = """<html><head><title>Кава на розі</title></head><body>
<a href="tel:+380671234567">067 123 45 67</a>
<a href="https://www.instagram.com/kava.lviv/">Instagram</a>
<a href="/kontakty">Контакти</a> <a href="/menu">Меню</a> <a href="/pro-nas">Про нас</a>
</body></html>"""
CONTACTS = """<html><body><p>Тел.: (044) 123 45 67, e-mail: info@kava.ua</p>
<a href="https://t.me/kava_chat">Telegram</a></body></html>"""


@pytest.fixture()
def web():
    return FakeWeb()


@pytest.fixture()
def dns():
    resolver = FakeResolver()
    resolver.add("kava.ua")
    return resolver


def collector(web, dns, **kwargs):
    fetcher = make_fetcher(web, dns)
    return ContactCollector(fetcher, **kwargs)


def test_collects_start_page_and_linked_contact_page(web, dns):
    web.page("kava.ua", "/", html=HOME)
    web.page("kava.ua", "/kontakty", html=CONTACTS)
    result = collector(web, dns, max_pages=2).collect("https://kava.ua/")

    assert result.error is None
    assert [(c.type, c.normalized) for c in result.contacts] == [
        (T.PHONE, "+380671234567"),
        (T.INSTAGRAM, "https://www.instagram.com/kava.lviv"),
        (T.TELEGRAM, "https://t.me/kava_chat"),   # links before free text on each page
        (T.PHONE, "+380441234567"),
        (T.EMAIL, "info@kava.ua"),
    ]
    assert {c.source_url for c in result.contacts} == {"https://kava.ua/", "https://kava.ua/kontakty"}
    assert all(c.source == "website" and c.obtained_at is not None for c in result.contacts)
    assert [p.url for p in result.pages] == ["https://kava.ua/", "https://kava.ua/kontakty"]
    # Only the site itself was requested: never Instagram or Telegram.
    assert set(web.hosts_requested()) == {"kava.ua"}
    paths = [r.url.raw_path.decode() for r in web.requests]
    assert paths == ["/robots.txt", "/", "/kontakty"]
    assert result.requests_made == 3


def test_page_limit(web, dns):
    web.page("kava.ua", "/", html=HOME)
    web.page("kava.ua", "/kontakty", html=CONTACTS)
    result = collector(web, dns, max_pages=1).collect("https://kava.ua/")
    assert [p.url for p in result.pages] == ["https://kava.ua/"]
    assert "/kontakty" not in [r.url.raw_path.decode() for r in web.requests]


def test_robots_txt_is_respected(web, dns):
    web.page("kava.ua", "/robots.txt", html="User-agent: *\nDisallow: /kontakty",
             content_type="text/plain")
    web.page("kava.ua", "/", html=HOME)
    web.page("kava.ua", "/kontakty", html=CONTACTS)
    result = collector(web, dns, max_pages=3).collect("https://kava.ua/")
    assert result.pages[1].error == "robots.txt забороняє завантаження сторінки"
    assert "/kontakty" not in [r.url.raw_path.decode() for r in web.requests]
    assert {c.normalized for c in result.contacts} == {"+380671234567",
                                                       "https://www.instagram.com/kava.lviv"}


def test_redirect_off_the_site_is_not_followed(web, dns):
    dns.add("www.instagram.com")
    web.redirect("kava.ua", "/", "https://www.instagram.com/kava.lviv/")
    result = collector(web, dns).collect("https://kava.ua/")
    assert result.contacts == []
    assert result.error.startswith("Редирект не виконано")
    assert "www.instagram.com" not in web.hosts_requested()


def test_redirect_within_the_site_is_followed(web, dns):
    dns.add("www.kava.ua")
    web.redirect("kava.ua", "/", "https://www.kava.ua/uk/")
    web.page("www.kava.ua", "/uk/", html=HOME)
    result = collector(web, dns, max_pages=1).collect("https://kava.ua/")
    assert result.pages[0].final_url == "https://www.kava.ua/uk/"
    assert result.contacts[0].source_url == "https://www.kava.ua/uk/"


def test_social_or_directory_url_is_never_fetched(web, dns):
    result = collector(web, dns).collect("https://www.instagram.com/kava.lviv/")
    assert result.error.startswith("Адреса не є власним сайтом")
    assert web.requests == []


def test_private_address_is_blocked(web, dns):
    dns.add("intranet.kava.ua", ["10.0.0.5"])
    result = collector(web, dns).collect("https://intranet.kava.ua/")
    assert result.contacts == [] and result.error
    assert web.requests == []


def test_unreachable_site(web):
    result = collector(web, FakeResolver()).collect("https://gone.ua/")
    assert result.contacts == []
    assert "не існує" in result.error


def test_http_error_page_gives_no_contacts(web, dns):
    web.page("kava.ua", "/", html=HOME, status=503)
    result = collector(web, dns).collect("https://kava.ua/")
    assert result.contacts == [] and result.error == "HTTP 503"


def test_per_type_limit(web, dns):
    phones = " ".join(f"<a href='tel:+3806712345{n:02d}'>x</a>" for n in range(10, 30))
    web.page("kava.ua", "/", html=f"<html><body>{phones}</body></html>")
    result = collector(web, dns, max_per_type=5).collect("https://kava.ua/")
    assert len(result.contacts) == 5 and result.skipped_over_limit == 15


def test_fetcher_follow_filter(web, dns):
    dns.add("other.ua")
    web.redirect("kava.ua", "/", "https://other.ua/")
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua/", follow=lambda url: False)
    assert result.error_kind == F.REDIRECT_REFUSED and result.status == 301
    assert web.hosts_requested() == ["kava.ua"]


def test_build_collector_uses_settings(env, monkeypatch, web, dns):
    monkeypatch.setenv("CONTACTS_MAX_PAGES", "2")
    monkeypatch.setenv("CONTACTS_MAX_PER_TYPE", "4")
    from app.core.config import get_settings
    get_settings.cache_clear()
    built = build_collector(transport=web.transport, resolver=dns, sleep=lambda s: None)
    try:
        assert built.max_pages == 2 and built.max_per_type == 4
        assert built.fetcher.max_redirects == get_settings().verification_max_redirects
    finally:
        built.close()


def test_robots_redirect_off_the_site_is_not_followed(web, dns):
    dns.add("www.facebook.com")
    web.redirect("kava.ua", "/robots.txt", "https://www.facebook.com/robots.txt")
    web.page("kava.ua", "/", html=HOME)
    result = collector(web, dns, max_pages=1).collect("https://kava.ua/")
    assert result.error is None and result.contacts
    assert set(web.hosts_requested()) == {"kava.ua"}


def test_without_robots_check(web, dns):
    web.page("kava.ua", "/", html=HOME)
    collector(web, dns, max_pages=1, respect_robots=False).collect("https://kava.ua/")
    assert [r.url.raw_path.decode() for r in web.requests] == ["/"]
