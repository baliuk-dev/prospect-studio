"""Synthetic database for performance checks (QA, stage 11.1). Developer tool.

Creates a NEW SQLite file with the full schema (alembic upgrade head) and fills it with
fake leads: businesses, sources with OSM-like tags, contacts, website statuses,
interactions, reminders and history. It never opens an existing file: the target path
must not exist, so the real database (storage/prospect.db) cannot be touched.

    .\\.venv\\Scripts\\python.exe scripts\\perf_dataset.py C:\\temp\\perf.db --leads 50000

Then point the app at it for a test run, e.g. DATABASE_URL=sqlite:///C:/temp/perf.db
(and WORKER_ENABLED=false) in a separate shell.
"""
import argparse
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NAMES = ("Кав'ярня", "Барбершоп", "Пекарня", "Автосервіс", "Квіти", "Стоматологія",
         "Фітнес", "Салон краси", "Піцерія", "Ветклініка", "Готель", "Магазин", "Ресторан",
         "Перукарня", "Манікюр", "Шиномонтаж", "Кондитерська", "Суші", "Оптика", "Аптека")
SUFFIXES = ("Сонце", "Лайм", "Старий Львів", "Victoria", "Smile", "Prime", "Едем", "Фенікс",
            "Затишок", "Карамель", "Oscar", "Вишня", "Mint", "Comfort", "Бриз", "Рута")
CITIES = (("Київ", "Київська"), ("Львів", "Львівська"), ("Одеса", "Одеська"),
          ("Харків", "Харківська"), ("Дніпро", "Дніпропетровська"), ("Вінниця", "Вінницька"),
          ("Житомир", "Житомирська"), ("Полтава", "Полтавська"), ("Чернігів", "Чернігівська"),
          ("Біла Церква", "Київська"), ("Дрогобич", "Львівська"), ("Умань", "Черкаська"),
          ("Луцьк", "Волинська"), ("Ужгород", "Закарпатська"), ("Суми", "Сумська"))
WEBSITE = ((None, 30), ("UNCERTAIN", 40), ("WEBSITE_FOUND", 12), ("WEBSITE_NOT_FOUND", 6),
           ("MANUAL_CONFIRMED_NO_WEBSITE", 7), ("WEBSITE_BROKEN", 5))
STATUS = (("NEW", 55), ("TO_CONTACT", 12), ("CONTACTED", 12), ("INTERESTED", 6),
          ("NEGOTIATION", 3), ("CLIENT", 3), ("REJECTED", 6), ("DO_NOT_CONTACT", 3))
PRIORITY = (("LOW", 15), ("MEDIUM", 60), ("HIGH", 18), ("URGENT", 7))
KINDS = ("CALL", "CALL", "MESSAGE", "MESSAGE", "CLIENT_REPLY", "MEETING", "NOTE")
HOURS = ("Mo-Fr 09:00-18:00", "Mo-Su 08:00-22:00", "Mo-Sa 10:00-20:00; Su off", "24/7")


def pick(rng: random.Random, weighted):
    values, weights = zip(*weighted)
    return rng.choices(values, weights=weights)[0]


def build(path: Path, leads: int, seed: int) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, insert, select

    from app.models import (
        ActivityLog,
        Business,
        BusinessSource,
        Category,
        Contact,
        Interaction,
        Reminder,
    )
    from app.models.verification import WebsiteCheck
    from app.services.deduplication.normalize import normalize_name

    url = f"sqlite:///{path.as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["skip_backup"] = True  # a brand-new file: nothing to protect
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    rng = random.Random(seed)
    now = datetime.now(timezone.utc)
    with engine.begin() as conn:
        categories = [row[0] for row in conn.execute(select(Category.id))]
    chunk = 2000
    business_id = 0
    with engine.begin() as conn:
        for start in range(0, leads, chunk):
            rows, sources, contacts, checks = [], [], [], []
            interactions, reminders, history = [], [], []
            for _ in range(start, min(leads, start + chunk)):
                business_id += 1
                city, region = rng.choice(CITIES)
                name = f"{rng.choice(NAMES)} «{rng.choice(SUFFIXES)}» {business_id}"
                website = pick(rng, WEBSITE)
                created = now - timedelta(days=rng.randint(0, 400), minutes=rng.randint(0, 1440))
                site_url = f"https://site{business_id}.com.ua" if website in (
                    "WEBSITE_FOUND", "WEBSITE_BROKEN") or (website == "UNCERTAIN"
                                                           and rng.random() < .1) else None
                rows.append(dict(
                    id=business_id, name=name, name_normalized=normalize_name(name),
                    category_id=rng.choice(categories) if rng.random() < .93 else None,
                    region_name=region, city_name=city,
                    address=f"вул. Шевченка, {rng.randint(1, 200)}" if rng.random() < .8 else None,
                    lat=50 + rng.random(), lon=30 + rng.random(), website_url=site_url,
                    website_status=website, website_confidence=.8 if website else None,
                    website_checked_at=created if website else None,
                    crm_status=pick(rng, STATUS), priority=pick(rng, PRIORITY),
                    is_deleted=False, created_at=created,
                    updated_at=created + timedelta(days=rng.randint(0, 30)),
                ))
                tags = {"name": name, "shop": "yes"}
                if rng.random() < .45:
                    tags["opening_hours"] = rng.choice(HOURS)
                if rng.random() < .01:
                    tags["disused:shop"] = "yes"
                sources.append(dict(business_id=business_id, source="osm",
                                    source_id=f"node/{business_id}", raw={"tags": tags},
                                    fetched_at=created))
                if rng.random() < .7:
                    contacts.append(dict(
                        business_id=business_id, type="PHONE",
                        value_raw=f"067 {business_id:07d}", value_normalized=f"+38067{business_id:07d}",
                        source="osm", obtained_at=created, is_primary=True))
                if rng.random() < .25:
                    contacts.append(dict(
                        business_id=business_id, type="INSTAGRAM",
                        value_raw=f"@biz{business_id}",
                        value_normalized=f"https://www.instagram.com/biz{business_id}",
                        source="osm", obtained_at=created, is_primary=True))
                if rng.random() < .15:
                    contacts.append(dict(
                        business_id=business_id, type="EMAIL", value_raw=f"info{business_id}@ukr.net",
                        value_normalized=f"info{business_id}@ukr.net", source="website",
                        obtained_at=created, is_primary=True))
                if website:
                    checks.append(dict(business_id=business_id, triggered_by="AUTO",
                                       started_at=created, finished_at=created, status=website,
                                       confidence=.8, reason="Синтетична перевірка",
                                       selected_url=site_url, found_urls=[], checked_domains=[]))
                for _ in range(rng.choice((0, 0, 0, 1, 1, 2, 3))):
                    when = now - timedelta(days=rng.randint(0, 120), hours=rng.randint(0, 23))
                    interactions.append(dict(business_id=business_id, kind=rng.choice(KINDS),
                                             text="Синтетичний запис", occurred_at=when,
                                             created_at=when, updated_at=when))
                if rng.random() < .16:
                    due = now + timedelta(days=rng.randint(-10, 20), hours=rng.randint(0, 23))
                    reminders.append(dict(business_id=business_id, due_at=due, text="Передзвонити",
                                          is_done=rng.random() < .3, created_at=now, updated_at=now))
                if rng.random() < .5:
                    history.append(dict(business_id=business_id, entity_type="business",
                                        entity_id=business_id, action="updated", field="crm_status",
                                        old_value="NEW", new_value=rows[-1]["crm_status"],
                                        actor="user", created_at=created))
            conn.execute(insert(Business.__table__), rows)
            conn.execute(insert(BusinessSource.__table__), sources)
            if contacts:
                conn.execute(insert(Contact.__table__), contacts)
            if checks:
                conn.execute(insert(WebsiteCheck.__table__), checks)
            if interactions:
                conn.execute(insert(Interaction.__table__), interactions)
            if reminders:
                conn.execute(insert(Reminder.__table__), reminders)
            if history:
                conn.execute(insert(ActivityLog.__table__), history)
            print(f"  {business_id} / {leads}", flush=True)
    engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path, help="new SQLite file (must not exist)")
    parser.add_argument("--leads", type=int, default=50000)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    path = args.path.resolve()
    if path.exists():
        print(f"Файл уже існує: {path}. Скрипт створює лише новий файл.", file=sys.stderr)
        return 2
    from app.core.config import get_settings

    main_db = get_settings().effective_database_url.removeprefix("sqlite:///")
    if Path(main_db).resolve() == path:
        print("Це шлях основної бази даних: скрипт її не змінює.", file=sys.stderr)
        return 2
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Створення синтетичної бази {path} ({args.leads} лідів)…")
    build(path, max(1, args.leads), args.seed)
    print("Готово.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
