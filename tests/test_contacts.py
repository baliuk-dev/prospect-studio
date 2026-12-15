import pytest

from app.models.business import ContactType
from app.services.contacts.extract import (
    contacts_from_osm_tags,
    normalize_email,
    normalize_social,
    website_from_osm_tags,
)
from app.services.contacts.phones import normalize_phone, split_phones


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("+38 (044) 123-45-67", "+380441234567"),
        ("+380671234567", "+380671234567"),
        ("067 123 45 67", "+380671234567"),
        ("80671234567", "+380671234567"),
        ("671234567", "+380671234567"),
        ("0038 067 123 45 67", "+380671234567"),
        ("067-123-45-67 доб. 12", "+380671234567"),
        ("+48 22 123 45 67", "+48221234567"),
        ("12345", None),
        ("+380 67 123", None),
        ("", None),
        (None, None),
        ("телефон", None),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_split_phones():
    assert split_phones("+380671234567; 044 123 45 67, 0501112233") == [
        "+380671234567", "044 123 45 67", "0501112233",
    ]
    assert split_phones("067 123 45 67 / 050 111 22 33") == ["067 123 45 67", "050 111 22 33"]
    assert split_phones(None) == []


def test_social_normalisation():
    assert normalize_social(ContactType.INSTAGRAM, "https://instagram.com/Kava.Lviv/") == \
        "https://www.instagram.com/kava.lviv"
    assert normalize_social(ContactType.INSTAGRAM, "@kava_lviv") == "https://www.instagram.com/kava_lviv"
    assert normalize_social(ContactType.TELEGRAM, "t.me/kava") == "https://t.me/kava"
    assert normalize_social(ContactType.TIKTOK, "kava") == "https://www.tiktok.com/@kava"
    assert normalize_social(ContactType.INSTAGRAM, "https://example.com/kava") is None
    assert normalize_social(ContactType.INSTAGRAM, "not a handle!") is None


def test_email_normalisation():
    assert normalize_email("Info@Kava.UA") == "info@kava.ua"
    assert normalize_email("mailto:a@b.com") == "a@b.com"
    assert normalize_email("not-an-email") is None


def test_contacts_from_osm_tags():
    tags = {
        "phone": "+380671234567; 067 123 45 67",
        "contact:mobile": "050 111 22 33",
        "email": "Info@Kava.ua",
        "contact:instagram": "kava.lviv",
        "website": "https://www.facebook.com/kavalviv",
    }
    found = {(c.type, c.normalized) for c in contacts_from_osm_tags(tags)}
    assert found == {
        (ContactType.PHONE, "+380671234567"),
        (ContactType.PHONE, "+380501112233"),
        (ContactType.EMAIL, "info@kava.ua"),
        (ContactType.INSTAGRAM, "https://www.instagram.com/kava.lviv"),
        (ContactType.FACEBOOK, "https://www.facebook.com/kavalviv"),
    }


def test_social_profile_is_not_a_website():
    assert website_from_osm_tags({"website": "https://instagram.com/kava"}) is None
    assert website_from_osm_tags({"website": "facebook.com/x;kava.ua"}) == "https://kava.ua"
    assert website_from_osm_tags({"contact:website": "http://kava.com.ua"}) == "http://kava.com.ua"
    assert website_from_osm_tags({"website": "javascript:alert(1)"}) is None
    assert website_from_osm_tags({}) is None

