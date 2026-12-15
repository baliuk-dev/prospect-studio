import pytest

from app.services.verification.aggregator import GUESS, SEARCH, SOURCE, Probe, decide

OWN = "OWN_SITE"


def probe(origin=SOURCE, status=200, error=None, cls=OWN, page=True, robots=False, **matches):
    return Probe(url="https://kava.ua/", origin=origin, final_url="https://kava.ua/",
                 status=status, error_kind=error, classification=cls, matches=matches,
                 page_read=page, robots_blocked=robots)


@pytest.mark.parametrize("p, expected", [
    (probe(SOURCE, name=True), "WEBSITE_FOUND"),
    (probe(SOURCE, phone=True), "WEBSITE_FOUND"),
    (probe(SOURCE), "UNCERTAIN"),                         # alive, nothing matched
    (probe(SOURCE, status=403, page=False), "UNCERTAIN"),  # bot protection
    (probe(SOURCE, status=None, error="TIMEOUT", page=False), "UNCERTAIN"),
    (probe(SOURCE, status=None, page=False, robots=True), "UNCERTAIN"),
    (probe(SOURCE, status=None, error="DNS_NOT_FOUND", page=False), "WEBSITE_BROKEN"),
    (probe(SOURCE, status=None, error="TLS", page=False), "WEBSITE_BROKEN"),
    (probe(SOURCE, status=None, error="BLOCKED", page=False), "WEBSITE_BROKEN"),
    (probe(SOURCE, status=404, page=False), "WEBSITE_BROKEN"),
    (probe(SOURCE, status=503, page=False), "WEBSITE_BROKEN"),
    (probe(SEARCH, name=True, city=True), "WEBSITE_FOUND"),
    (probe(SEARCH, name=True), "UNCERTAIN"),
    (probe(GUESS, address=True), "WEBSITE_FOUND"),
    (probe(GUESS, name=True, city=True), "UNCERTAIN"),     # a name is not enough for a guess
    (probe(GUESS, status=None, error="DNS_NOT_FOUND", page=False), "UNCERTAIN"),
    (probe(SOURCE, cls="SOCIAL", name=True), "UNCERTAIN"),  # redirected to a profile
])
def test_single_probe_rules(p, expected):
    assert decide([p], search_ran=False).status == expected


def test_found_picks_the_strongest_candidate():
    weak = probe(SOURCE, name=True)
    strong = probe(GUESS, phone=True, address=True, name=True)
    strong.final_url = "https://kava.com.ua/"
    decision = decide([weak, strong], search_ran=False)
    assert decision.status == "WEBSITE_FOUND"
    assert decision.selected_url == "https://kava.com.ua/"
    assert decision.confidence == 0.95
    assert set(decision.found_urls) == {"https://kava.ua/", "https://kava.com.ua/"}


def test_found_beats_broken_source():
    dead = probe(SOURCE, status=None, error="DNS_NOT_FOUND", page=False)
    alive = probe(GUESS, phone=True)
    assert decide([dead, alive], search_ran=False).status == "WEBSITE_FOUND"


def test_not_found_requires_a_search_that_ran():
    assert decide([], search_ran=True).status == "WEBSITE_NOT_FOUND"
    no_source = decide([], search_ran=False)
    assert no_source.status == "UNCERTAIN"
    assert "пошуковий провайдер не налаштовано" in no_source.reason
    social = decide([], search_ran=False, social_urls=["https://instagram.com/kava"])
    assert "профілі" in social.reason


def test_confidence_is_bounded():
    for p in (probe(SOURCE, name=True, phone=True, address=True, city=True), probe(SOURCE)):
        decision = decide([p], search_ran=False)
        assert 0 <= decision.confidence <= 0.98
    assert decide([probe(SOURCE)], search_ran=False).confidence <= 0.5

