"""collect_contacts: sources + confirmed website, idempotent re-collection (no network)."""
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import Business, BusinessSource, Contact, WebsiteCheck
from app.models.business import ContactType as T
from app.models.verification import WebsiteStatus
from app.services.contacts import service, store
from app.services.contacts.factory import build_collector
from tests.verification_fakes import FakeResolver, FakeWeb

SITE = """<html><head><title>Кава на розі</title></head><body>
<a href="tel:+380441234567">044 123 45 67</a> <a href="mailto:info@kava.ua">Пошта</a>
<a href="https://www.instagram.com/kava.lviv/">Instagram</a>
<a href="https://www.tiktok.com/@kava.lviv">TikTok</a></body></html>"""
TAGS = {"phone": "067 123 45 67", "contact:instagram": "kava.lviv",
        "contact:telegram": "https://t.me/kava_chat", "contact:youtube": "https://youtube.com/@kava"}


def add_business(db, *, status=WebsiteStatus.WEBSITE_FOUND, selected="https://kava.ua/",
                 tags=None):
    business = Business(name="Кава на розі", name_normalized="кава на розі", city_name="Вінниця",
                        website_status=status)
    db.add(business)
    db.flush()
    db.add(BusinessSource(business_id=business.id, source="osm", source_id=f"node/{business.id}",
                          source_url=f"https://www.openstreetmap.org/node/{business.id}",
                          raw={"type": "node", "id": business.id,
                               "tags": TAGS if tags is None else tags}))
    if status:
        found = status == WebsiteStatus.WEBSITE_FOUND
        db.add(WebsiteCheck(business_id=business.id, status=status,
                            selected_url=selected if found else None))
    db.commit()
    return business


def contacts(db, business_id):
    return db.scalars(select(Contact).where(Contact.business_id == business_id)
                      .order_by(Contact.id)).all()


@pytest.fixture()
def web():
    fake = FakeWeb()
    fake.page("kava.ua", "/", html=SITE)
    return fake


@pytest.fixture()
def collector(migrated_env, web):
    dns = FakeResolver()
    dns.add("kava.ua")
    built = build_collector(transport=web.transport, resolver=dns, sleep=lambda s: None)
    yield built
    built.close()


def test_collect_from_sources_and_confirmed_site(db, collector, web):
    business = add_business(db)
    result = service.collect_contacts(db, business.id, collector)

    assert result.site_url == "https://kava.ua/" and result.errors == []
    assert (result.found, result.added, result.known) == (7, 7, 0)
    assert result.added_by_source == {"osm": 4, "website": 3}
    stored = [(c.type, c.value_normalized, c.source, c.is_primary)
              for c in contacts(db, business.id)]
    assert stored == [
        (T.PHONE, "+380671234567", "osm", True),
        (T.INSTAGRAM, "https://www.instagram.com/kava.lviv", "osm", True),
        (T.TELEGRAM, "https://t.me/kava_chat", "osm", True),
        (T.OTHER, "https://www.youtube.com/@kava", "osm", True),
        (T.PHONE, "+380441234567", "website", False),
        (T.EMAIL, "info@kava.ua", "website", True),
        (T.TIKTOK, "https://www.tiktok.com/@kava.lviv", "website", True),
    ]
    rows = contacts(db, business.id)
    assert rows[0].source_url == f"https://www.openstreetmap.org/node/{business.id}"
    assert rows[4].source_url == "https://kava.ua/"
    assert store.main_contact(db, business.id).value_normalized == "+380671234567"
    assert set(web.hosts_requested()) == {"kava.ua"}


def test_recollection_creates_no_duplicates_and_keeps_old_data(db, collector, web):
    business = add_business(db)
    service.collect_contacts(db, business.id, collector)
    before = [(c.id, c.value_raw, c.source, c.obtained_at, c.is_primary)
              for c in contacts(db, business.id)]

    # The site changes: one contact disappears, a new one appears.
    web.page("kava.ua", "/", html=SITE.replace("mailto:info@kava.ua", "mailto:hello@kava.ua"))
    again = service.collect_contacts(db, business.id, collector)

    assert (again.added, again.known) == (1, 6)
    after = contacts(db, business.id)
    assert [(c.id, c.value_raw, c.source, c.obtained_at, c.is_primary)
            for c in after[:len(before)]] == before
    assert "info@kava.ua" in {c.value_normalized for c in after}   # not erased
    assert after[-1].value_normalized == "hello@kava.ua" and not after[-1].is_primary


@pytest.mark.parametrize("status", [WebsiteStatus.UNCERTAIN, WebsiteStatus.WEBSITE_BROKEN,
                                    WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, None])
def test_unconfirmed_site_is_not_read(db, collector, web, status):
    business = add_business(db, status=status)
    business.website_url = "https://kava.ua/"
    db.commit()
    result = service.collect_contacts(db, business.id, collector)
    assert result.site_url is None and "не підтверджено" in result.site_skipped_reason
    assert result.added == 4  # sources only
    assert web.requests == []


def test_found_status_without_selected_url(db, collector, web):
    business = add_business(db, selected=None)
    result = service.collect_contacts(db, business.id, collector)
    assert result.site_skipped_reason == "Немає перевірки з підтвердженим сайтом"
    assert web.requests == []


def test_without_collector_only_sources_are_used(db):
    business = add_business(db)
    result = service.collect_contacts(db, business.id)
    assert result.added == 4 and result.site_url is None


def test_no_published_contacts_means_none_stored(db, collector, web):
    web.page("kava.ua", "/", html="<html><body><h1>Кава на розі</h1></body></html>")
    business = add_business(db, tags={"name": "Кава на розі"})
    result = service.collect_contacts(db, business.id, collector)
    assert (result.found, result.added) == (0, 0)
    assert contacts(db, business.id) == []


def test_site_error_is_reported_and_sources_still_stored(db, collector, web):
    web.page("kava.ua", "/", html="oops", status=500)
    business = add_business(db)
    result = service.collect_contacts(db, business.id, collector)
    assert result.errors and result.added == 4


def test_collector_crash_does_not_lose_source_contacts(db):
    class Broken:
        def collect(self, url):
            raise RuntimeError("boom")

    business = add_business(db)
    result = service.collect_contacts(db, business.id, Broken())
    assert result.errors == ["RuntimeError: boom"] and result.added == 4


def test_merged_business_collects_into_the_live_one(db):
    keep = add_business(db, status=None)
    drop = add_business(db, status=None, tags={"email": "info@kava.ua"})
    db.query(BusinessSource).filter(BusinessSource.business_id == drop.id).update(
        {"business_id": keep.id})
    drop.is_deleted, drop.merged_into_id = True, keep.id
    db.commit()
    result = service.collect_contacts(db, drop.id)
    assert result.business_id == keep.id
    assert "info@kava.ua" in {c.value_normalized for c in contacts(db, keep.id)}
    assert contacts(db, drop.id) == []


def test_unknown_business(db):
    with pytest.raises(service.ContactCollectionError):
        service.collect_contacts(db, 999)


def test_concurrent_insert_is_retried(db, monkeypatch):
    business = add_business(db, status=None)
    real = store.add_contacts
    calls = []

    def flaky(session, business_id, found):
        calls.append(1)
        if len(calls) == 1:
            raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))
        return real(session, business_id, found)

    monkeypatch.setattr(service, "add_contacts", flaky)
    result = service.collect_contacts(db, business.id)
    assert len(calls) == 2 and result.added == 4
