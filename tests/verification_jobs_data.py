"""Shared data for VERIFICATION job and API tests. Fake DNS / HTTP only, no network."""
from app.core.config import get_settings
from app.database.session import get_session_factory
from app.models import Business, BusinessSource, Contact, WebsiteCheck
from app.models.business import ContactType
from app.services.contacts.factory import build_collector
from app.services.verification.factory import build_engine
from app.services.verification.orchestrator import make_verification_handler
from app.workers import queue
from app.workers.runner import run_job

SITE = """<html><head><title>Кава на розі</title></head><body>
<p>Вінниця, вул. Соборна, 15</p><p>Тел. (067) 123-45-67</p>
<a href="tel:+380441234567">044 123 45 67</a> <a href="mailto:info@kava.ua">Пошта</a>
<a href="https://www.instagram.com/kava.lviv/">Instagram</a>
<a href="/kontakty">Контакти</a></body></html>"""
CONTACTS_PAGE = """<html><body><h1>Контакти</h1>
<a href="https://t.me/kava_vn">Telegram</a> <a href="mailto:hello@kava.ua">hello@kava.ua</a>
</body></html>"""


def noop(_seconds) -> None:
    return None


def add_business(db, name="Кава на розі", *, tags=None, status=None, selected=None,
                 phone="+380671234567", job_id=None, city="Вінниця",
                 address="вулиця Соборна, 15"):
    from app.services.deduplication.normalize import normalize_name

    business = Business(name=name, name_normalized=normalize_name(name), city_name=city,
                        address=address, website_status=status,
                        website_url=(tags or {}).get("website"))
    db.add(business)
    db.flush()
    db.add(BusinessSource(business_id=business.id, source="osm", source_id=f"node/{business.id}",
                          source_url=f"https://www.openstreetmap.org/node/{business.id}",
                          job_id=job_id,
                          raw={"type": "node", "id": business.id, "tags": dict(tags or {})}))
    if phone:
        db.add(Contact(business_id=business.id, type=ContactType.PHONE, value_raw=phone,
                       value_normalized=phone, source="osm", is_primary=True))
    if selected:
        db.add(WebsiteCheck(business_id=business.id, status=status, selected_url=selected,
                            confidence=0.9, reason="earlier check"))
    db.commit()
    return business


def kava_site(web, dns, host="kava.ua"):
    dns.add(host)
    web.page(host, "/", html=SITE)
    web.page(host, "/kontakty", html=CONTACTS_PAGE)


def fake_handler(web, dns, *, engine_wrapper=None):
    def engine_factory(ctx):
        engine = build_engine(ctx.settings, transport=web.transport, resolver=dns, sleep=noop)
        return engine_wrapper(engine) if engine_wrapper else engine

    def collector_factory(ctx):
        return build_collector(ctx.settings, transport=web.transport, resolver=dns, sleep=noop)

    return make_verification_handler(engine_factory, collector_factory)


def run_claimed(job_id: int, handler, stop_event=None) -> str:
    factory = get_session_factory()
    with factory() as db:
        assert queue.claim_next(db) == job_id
    return run_job(factory, job_id, {"VERIFICATION": handler}, get_settings(), stop_event)
