import pytest

from app.models.verification import CheckStep
from app.services.verification.matching import BusinessFacts
from app.services.verification.pipeline import VerificationEngine
from app.services.verification.search_providers.base import SearchError, SearchHit
from tests.verification_fakes import FakeResolver, FakeWeb, make_fetcher

OWN_PAGE = """<html><head><title>Кава на розі</title></head>
<body><p>Вінниця, вул. Соборна, 15</p><p>Тел. (067) 123-45-67</p></body></html>"""


def facts(urls=(), **kwargs):
    base = dict(business_id=1, name="Кава на розі", city="Вінниця", address="вулиця Соборна, 15",
                phones=("+380671234567",), source_urls=tuple(urls))
    base.update(kwargs)
    return BusinessFacts(**base)


class FakeSearch:
    name = "fake"
    available = True

    def __init__(self, hits=None, error=None):
        self.hits, self.error, self.queries = hits or [], error, []

    def search(self, query, limit=10):
        self.queries.append(query)
        if self.error:
            raise SearchError(self.error)
        return self.hits


@pytest.fixture()
def web():
    return FakeWeb()


@pytest.fixture()
def dns():
    return FakeResolver()


def engine(web, dns, **kwargs):
    params = dict(respect_robots=True, domain_guessing=True, guess_tlds=("com.ua", "ua"),
                  max_guesses=4)
    params.update(kwargs)
    return VerificationEngine(make_fetcher(web, dns), **params)


def steps(outcome):
    return [record.step for record in outcome.evidence]


def test_osm_website_confirmed_on_the_page(web, dns):
    dns.add("kava.ua")
    web.page("kava.ua", "/", html=OWN_PAGE)
    outcome = engine(web, dns).run(facts([("http://kava.ua", "osm", "website")]))
    assert outcome.status == "WEBSITE_FOUND"
    assert outcome.selected_url == "http://kava.ua/"
    assert outcome.confidence >= 0.9
    assert outcome.checked_domains == ["kava.ua"]
    probe = [r for r in outcome.evidence if r.step == CheckStep.DOMAIN_PROBE][0]
    assert probe.http_status == 200 and probe.classification == "OWN_SITE"
    assert probe.matches == {"name": True, "phone": True, "address": True, "city": True}
    assert probe.snippet.startswith("Кава на розі")
    # Confirmed by the source: no guessing, no search.
    assert CheckStep.SEARCH_NAME_VARIANTS not in steps(outcome)
    assert web.hosts_requested() == ["kava.ua", "kava.ua"]  # robots.txt + page


def test_osm_website_redirecting_to_instagram_is_not_a_site(web, dns):
    dns.add("kava.ua")
    web.redirect("kava.ua", "/", "https://www.instagram.com/kava/")
    dns.add("www.instagram.com")
    web.page("www.instagram.com", "/kava/", html="<title>Instagram</title>")
    outcome = engine(web, dns, domain_guessing=False).run(facts([("kava.ua", "osm", "website")]))
    probe = [r for r in outcome.evidence if r.step == CheckStep.DOMAIN_PROBE][0]
    assert probe.classification == "SOCIAL"
    assert outcome.status == "UNCERTAIN"


def test_social_link_in_source_fields_is_recorded_not_probed(web, dns):
    outcome = engine(web, dns, domain_guessing=False).run(
        facts([("https://instagram.com/kava", "osm", "website")]))
    record = outcome.evidence[0]
    assert (record.step, record.classification) == (CheckStep.SOURCE_FIELDS, "SOCIAL")
    assert web.requests == [] and dns.calls == []
    assert outcome.status == "UNCERTAIN"
    assert "профілі" in outcome.reason


def test_dead_osm_domain_is_broken(web, dns):
    outcome = engine(web, dns).run(facts([("https://dead-kava.ua", "osm", "website")]))
    assert outcome.status == "WEBSITE_BROKEN"
    assert "DNS_NOT_FOUND" in outcome.reason
    assert web.requests == []  # only DNS lookups, no HTTP to non-existent hosts


def test_osm_site_with_server_error_is_broken(web, dns):
    dns.add("kava.ua")
    web.page("kava.ua", "/", status=502, html="bad gateway")
    outcome = engine(web, dns, domain_guessing=False).run(facts([("https://kava.ua", "osm", "website")]))
    assert outcome.status == "WEBSITE_BROKEN"


def test_bot_protection_is_uncertain(web, dns):
    dns.add("kava.ua")
    web.page("kava.ua", "/", status=403, html="denied")
    outcome = engine(web, dns, domain_guessing=False).run(facts([("https://kava.ua", "osm", "website")]))
    assert outcome.status == "UNCERTAIN"
    assert "403" in outcome.reason


def test_robots_txt_is_respected(web, dns):
    dns.add("kava.ua")
    web.page("kava.ua", "/robots.txt", html="User-agent: *\nDisallow: /", content_type="text/plain")
    web.page("kava.ua", "/", html=OWN_PAGE)
    outcome = engine(web, dns, domain_guessing=False).run(facts([("https://kava.ua", "osm", "website")]))
    assert outcome.status == "UNCERTAIN"
    assert "robots.txt" in outcome.reason
    assert [r.url.path for r in web.requests] == ["/robots.txt"]  # page itself not fetched


def test_private_address_in_osm_is_blocked(web, dns):
    dns.add("intranet-kava.ua", ["10.0.0.7"])
    outcome = engine(web, dns, domain_guessing=False).run(
        facts([("http://intranet-kava.ua", "osm", "website"), ("http://127.0.0.1", "osm", "url")]))
    assert outcome.status == "WEBSITE_BROKEN"
    assert web.requests == []
    errors = [r.error for r in outcome.evidence if r.error]
    assert any("SSRF" in e for e in errors)


def test_no_website_and_no_provider_is_uncertain(web, dns):
    outcome = engine(web, dns).run(facts())
    assert outcome.status == "UNCERTAIN"
    assert "пошуковий провайдер не налаштовано" in outcome.reason
    assert CheckStep.SEARCH_NAME_CITY in steps(outcome)
    guesses = [r for r in outcome.evidence if r.step == CheckStep.SEARCH_NAME_VARIANTS]
    assert "kavanarozi.com.ua" in guesses[0].snippet
    assert len(dns.calls) == 4 and web.requests == []   # max_guesses DNS lookups, no HTTP


def test_guessed_domain_confirmed_by_phone(web, dns):
    dns.add("kavanarozi.ua")
    web.page("kavanarozi.ua", "/", html=OWN_PAGE)
    outcome = engine(web, dns).run(facts())
    assert outcome.status == "WEBSITE_FOUND"
    assert outcome.selected_url == "https://kavanarozi.ua/"
    assert "kavanarozi.ua" in outcome.checked_domains


def test_guessed_domain_with_name_only_is_uncertain(web, dns):
    dns.add("kavanarozi.com.ua")
    web.page("kavanarozi.com.ua", "/", html="<title>Кава на розі</title><p>Київ</p>")
    outcome = engine(web, dns).run(facts())
    assert outcome.status == "UNCERTAIN"
    assert "kavanarozi.com.ua" in outcome.found_urls[0]


def test_search_provider_with_only_directories_gives_not_found(web, dns):
    search = FakeSearch([SearchHit("https://www.tripadvisor.com/x", "Кава на розі"),
                         SearchHit("https://instagram.com/kava", "kava")])
    outcome = engine(web, dns, search=search, domain_guessing=False).run(facts())
    assert search.queries == ['"Кава на розі" Вінниця']
    assert outcome.status == "WEBSITE_NOT_FOUND"
    classes = [r.classification for r in outcome.evidence if r.step == CheckStep.SEARCH_NAME_CITY]
    assert classes == ["DIRECTORY", "SOCIAL"]


def test_search_hit_confirmed_by_name_and_city(web, dns):
    dns.add("smachno.vn.ua")
    web.page("smachno.vn.ua", "/", html="<title>Кава на розі</title><p>м. Вінниця</p>")
    search = FakeSearch([SearchHit("https://smachno.vn.ua/", "Кава на розі")])
    outcome = engine(web, dns, search=search, domain_guessing=False).run(facts(phones=()))
    assert outcome.status == "WEBSITE_FOUND"


def test_search_failure_keeps_uncertain(web, dns):
    search = FakeSearch(error="quota exceeded")
    outcome = engine(web, dns, search=search, domain_guessing=False).run(facts())
    assert outcome.status == "UNCERTAIN"
    assert "quota exceeded" in outcome.reason


def test_probe_limit(web, dns):
    urls = [(f"https://site{i}.ua", "osm", "website") for i in range(5)]
    outcome = engine(web, dns, max_probes=2, domain_guessing=False).run(facts(urls))
    assert len(outcome.checked_domains) == 2
    assert sum(1 for r in outcome.evidence if r.error and "ліміт" in r.error) == 3


def test_same_host_is_probed_once(web, dns):
    dns.add("kava.ua")
    web.page("kava.ua", "/", html=OWN_PAGE)
    outcome = engine(web, dns).run(facts([("https://kava.ua", "osm", "website"),
                                          ("http://www.kava.ua/", "osm", "contact:website")]))
    assert outcome.checked_domains == ["kava.ua"]

