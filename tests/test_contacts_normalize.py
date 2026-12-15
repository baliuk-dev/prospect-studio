"""Phones, e-mails and social links: normalisation and discovery rules (no network)."""
import pytest

from app.models.business import ContactType as T
from app.services.contacts.emails import emails_from_mailto, find_emails_in_text, is_public_email
from app.services.contacts.extract import contacts_from_osm_tags, normalize_social
from app.services.contacts.phones import find_phones_in_text, is_plausible_phone
from app.services.contacts.social import normalize_other, social_from_url, social_platform


# ---------- phones ----------

@pytest.mark.parametrize(
    "text, expected",
    [
        ("Тел.: +38 (067) 123-45-67", ["+380671234567"]),
        ("(044) 123 45 67", ["+380441234567"]),
        ("0671234567", ["+380671234567"]),
        ("+380 67 123 4567", ["+380671234567"]),
        ("8 067 123 45 67", ["+380671234567"]),
        ("(0432) 55-12-34", ["+380432551234"]),
        ("0 800 123 456", ["+380800123456"]),
        ("+48 22 123 45 67", ["+48221234567"]),
        # two numbers in one run of digits are split at token boundaries
        ("067 123 45 67 050 111 22 33", ["+380671234567", "+380501112233"]),
        ("буд. 15 067 123 45 67", ["+380671234567"]),
    ],
)
def test_find_phones_in_text(text, expected):
    assert [phone for _, phone in find_phones_in_text(text)] == expected


@pytest.mark.parametrize(
    "text",
    [
        "з 01.09.2024 по 30.09.2024",
        "IBAN UA21 3223 1300 0002 6007 2335 6600 1",
        "ЄДРПОУ 12345678",
        "Ціна 1 200 000 грн",
        "Замовлення 671234567",          # no leading 0 / +38: not a phone in page text
        "099 999 99 99",                  # placeholder
        "0123456789",                     # no such operator / area code
        "Арт. 2024-0671234567",           # glued to other digits
    ],
)
def test_not_phones_in_text(text):
    assert find_phones_in_text(text) == []


def test_raw_value_keeps_brackets_and_limit():
    assert find_phones_in_text("(044) 123 45 67")[0][0] == "(044) 123 45 67"
    many = " ".join(f"067 123 45 {n:02d}" for n in range(10, 40))
    assert len(find_phones_in_text(many, limit=5)) == 5


def test_is_plausible_phone():
    assert is_plausible_phone("+380671234567")
    assert not is_plausible_phone("+380121234567")   # operator code 01x does not exist
    assert not is_plausible_phone("+380670000000")   # repeated subscriber digits
    assert not is_plausible_phone("+38067123456")    # wrong length
    assert not is_plausible_phone("0671234567")      # not E.164
    assert not is_plausible_phone(None)
    assert is_plausible_phone("+48221234567")


# ---------- e-mails ----------

def test_find_emails_in_text():
    text = ("Пишіть: Info@Kava.ua. Або sales@kava.com.ua, logo@2x.png, user@example.com, "
            "abc123@o1.ingest.sentry.io, noreply@kava.ua, a.b@c")
    assert find_emails_in_text(text) == [("Info@Kava.ua", "info@kava.ua"),
                                         ("sales@kava.com.ua", "sales@kava.com.ua")]


def test_emails_from_mailto():
    assert emails_from_mailto("info%40kava.ua?subject=Hi") == [("info@kava.ua", "info@kava.ua")]
    assert [e for _, e in emails_from_mailto("a@kava.ua, b@kava.ua")] == ["a@kava.ua", "b@kava.ua"]
    assert emails_from_mailto("not-an-email") == []


def test_is_public_email():
    assert is_public_email("info@kava.ua")
    assert not is_public_email("icon@3x.webp")
    assert not is_public_email("name@domain.com")
    assert not is_public_email("info@kava..ua")


# ---------- social links ----------

@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://instagram.com/Kava.Lviv/", (T.INSTAGRAM, "https://www.instagram.com/kava.lviv")),
        ("https://www.instagram.com/kava.lviv/?igshid=abc", (T.INSTAGRAM, "https://www.instagram.com/kava.lviv")),
        ("https://www.instagram.com/_u/kava", (T.INSTAGRAM, "https://www.instagram.com/kava")),
        ("https://m.facebook.com/kava.lviv/posts/1", (T.FACEBOOK, "https://www.facebook.com/kava.lviv")),
        ("https://facebook.com/profile.php?id=123&ref=a", (T.FACEBOOK, "https://www.facebook.com/profile.php?id=123")),
        ("https://facebook.com/pg/kava/about", (T.FACEBOOK, "https://www.facebook.com/kava")),
        ("https://t.me/s/kavachan", (T.TELEGRAM, "https://t.me/kavachan")),
        ("https://www.tiktok.com/@Kava/video/1", (T.TIKTOK, "https://www.tiktok.com/@kava")),
        ("https://www.youtube.com/@KavaUA", (T.OTHER, "https://www.youtube.com/@kavaua")),
        ("https://www.youtube.com/channel/UCabcdefghijk12345",
         (T.OTHER, "https://www.youtube.com/channel/UCabcdefghijk12345")),
        ("https://www.linkedin.com/company/Kava-UA/", (T.OTHER, "https://www.linkedin.com/company/kava-ua")),
        ("https://twitter.com/KavaUA", (T.OTHER, "https://x.com/kavaua")),
        ("https://www.threads.net/@kava", (T.OTHER, "https://www.threads.net/@kava")),
        ("https://api.whatsapp.com/send?phone=380671234567&text=hi", (T.OTHER, "https://wa.me/380671234567")),
        ("https://wa.me/380671234567", (T.OTHER, "https://wa.me/380671234567")),
        ("viber://chat?number=%2B380671234567", (T.OTHER, "viber://chat?number=%2B380671234567")),
    ],
)
def test_social_from_url(url, expected):
    assert social_from_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/p/ABC123/",          # a post
        "https://instagram.com/reel/xyz",
        "https://www.facebook.com/sharer/sharer.php?u=x",  # share button
        "https://l.facebook.com/l.php?u=x",             # redirect wrapper
        "https://facebook.com/profile.php",             # no id
        "https://t.me/share/url?url=x",
        "https://t.me/+AbCd",                           # invite link
        "https://t.me/joinchat/xyz",
        "https://vm.tiktok.com/ZMabc/",                 # short link
        "https://www.youtube.com/watch?v=x",            # a video
        "https://youtu.be/x",
        "https://twitter.com/intent/tweet?text=x",
        "https://www.linkedin.com/shareArticle?url=x",
        "https://kava.ua/contacts",
        "javascript:void(0)",
        "",
    ],
)
def test_not_profiles(url):
    assert social_from_url(url) is None


def test_stage5_social_normalisation_is_unchanged():
    assert normalize_social(T.INSTAGRAM, "@kava_lviv") == "https://www.instagram.com/kava_lviv"
    assert normalize_social(T.TELEGRAM, "t.me/kava") == "https://t.me/kava"
    assert normalize_social(T.TIKTOK, "kava") == "https://www.tiktok.com/@kava"
    assert normalize_social(T.INSTAGRAM, "explore") is None  # reserved word is not a handle


def test_social_platform():
    assert social_platform("https://wa.me/380671234567") == "whatsapp"
    assert social_platform("https://www.instagram.com/kava") == "instagram"
    assert social_platform("https://www.youtube.com/@kava") == "youtube"
    assert social_platform("viber://chat?number=%2B380671234567") == "viber"
    assert social_platform("https://kava.ua") is None
    assert normalize_other("https://kava.ua") is None


def test_osm_tags_other_channels():
    tags = {
        "contact:youtube": "https://www.youtube.com/@KavaUA",
        "contact:twitter": "@KavaUA",
        "contact:whatsapp": "+380 67 123 45 67",
        "contact:viber": "067 123 45 67",
        "contact:linkedin": "not a url",
        "website": "https://www.youtube.com/@KavaUA",  # same channel: stored once
    }
    found = {(c.type, c.normalized) for c in contacts_from_osm_tags(tags)}
    assert found == {
        (T.OTHER, "https://www.youtube.com/@kavaua"),
        (T.OTHER, "https://x.com/kavaua"),
        (T.OTHER, "https://wa.me/380671234567"),
        (T.OTHER, "viber://chat?number=%2B380671234567"),
    }
