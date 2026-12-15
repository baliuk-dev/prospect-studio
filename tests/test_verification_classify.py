import pytest

from app.services.verification.candidates import guess_domains, source_urls_from_tags
from app.services.verification.classify import UrlClassifier, site_host


@pytest.mark.parametrize("url, expected", [
    ("https://kava.ua/", "OWN_SITE"),
    ("kava.com.ua", "OWN_SITE"),
    ("https://www.instagram.com/kava/", "SOCIAL"),
    ("https://m.facebook.com/kava", "SOCIAL"),
    ("https://t.me/kava", "SOCIAL"),
    ("https://linktr.ee/kava", "SOCIAL"),
    ("https://www.google.com/maps/place/Kava", "MAP"),
    ("https://maps.app.goo.gl/abc", "MAP"),
    ("https://www.openstreetmap.org/node/1", "MAP"),
    ("https://2gis.ua/vinnytsia/firm/1", "MAP"),
    ("https://www.google.com/search?q=kava", "DIRECTORY"),
    ("https://www.tripadvisor.com/Restaurant-1", "DIRECTORY"),
    ("https://www.tripadvisor.co.uk/Restaurant-1", "DIRECTORY"),
    ("https://kava.prom.ua/", "DIRECTORY"),
    ("https://booksy.com/uk-ua/1", "DIRECTORY"),
    ("https://bit.ly/x", "OTHER"),
    ("https://docs.google.com/forms/d/1", "OTHER"),
    ("http://93.184.216.34/", "OTHER"),
    ("", "OTHER"),
    ("not a url", "OTHER"),
])
def test_classify(url, expected):
    assert UrlClassifier().classify(url) == expected


def test_lookalike_domains_are_not_matched():
    classifier = UrlClassifier()
    assert classifier.classify("https://notinstagram.com/") == "OWN_SITE"
    assert classifier.classify("https://instagram.com.kava.ua/") == "OWN_SITE"
    assert classifier.classify("https://google.com/") == "OWN_SITE"  # not /maps, not /search


def test_extra_domains_from_settings():
    classifier = UrlClassifier(extra_directory=["visit.vn.ua"], extra_social=["sociala.ua"],
                               extra_map=["mapa.ua/place"])
    assert classifier.classify("https://visit.vn.ua/kava") == "DIRECTORY"
    assert classifier.classify("https://sociala.ua/kava") == "SOCIAL"
    assert classifier.classify("https://mapa.ua/place/1") == "MAP"
    assert classifier.classify("https://mapa.ua/") == "OWN_SITE"


def test_site_host():
    assert site_host("https://WWW.Kava.ua/x") == "kava.ua"
    assert site_host("kava.ua") == "kava.ua"
    assert site_host(None) is None


def test_source_urls_from_tags():
    tags = {"website": "https://kava.ua; https://instagram.com/kava", "contact:website": "kava.com.ua",
            "url": "", "contact:url": "http://kava.ua/menu", "phone": "+380"}
    assert source_urls_from_tags(tags) == [
        ("https://kava.ua", "website"), ("https://instagram.com/kava", "website"),
        ("kava.com.ua", "contact:website"), ("http://kava.ua/menu", "contact:url"),
    ]
    assert source_urls_from_tags({}) == []


def test_guess_domains():
    assert guess_domains("Кава на розі", "Вінниця", ["com.ua", "ua", "com"], 10) == [
        "kavanarozi.com.ua", "kavanarozi.ua", "kavanarozi.com",
        "kava-na-rozi.com.ua", "kava-na-rozi.ua", "kava-na-rozi.com",
        "kavanarozi-vinnitsya.com.ua", "kavanarozi-vinnitsya.ua", "kavanarozi-vinnitsya.com",
    ]
    assert guess_domains("ТОВ «Смачна Хата»", None, ["ua"], 10) == ["smachnakhata.ua",
                                                                     "smachna-khata.ua"]
    assert len(guess_domains("Кава на розі", "Вінниця", ["com.ua", "ua", "com"], 4)) == 4


@pytest.mark.parametrize("name", ["Кафе", "Аптека", "Coffee Bar", "ТОВ Кав'ярня", "Ок", "!!!"])
def test_generic_or_short_names_produce_no_guesses(name):
    assert guess_domains(name, "Київ", ["ua"], 6) == []

