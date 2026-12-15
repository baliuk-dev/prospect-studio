"""Response times of the main pages and API on a database (QA 11.1, 11.7). Developer tool.

Runs the app in-process (no network, the worker is off) against the given SQLite file
and prints the median time of several requests per endpoint. Only GET requests are
made, plus one Excel export into a temporary folder: the database is not changed
(use a copy or a synthetic base from scripts/perf_dataset.py anyway).

    .\\.venv\\Scripts\\python.exe scripts\\perf_check.py C:\\temp\\perf.db
"""
import argparse
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE = [
    ("Leads: за замовчуванням", "GET", "/api/crm/leads?limit=50"),
    ("Leads: назва А-Я", "GET", "/api/crm/leads?sort=name&direction=asc"),
    ("Leads: місто", "GET", "/api/crm/leads?sort=city&direction=asc"),
    ("Leads: CRM-статус", "GET", "/api/crm/leads?sort=status&direction=asc"),
    ("Leads: пріоритет", "GET", "/api/crm/leads?sort=priority&direction=desc"),
    ("Leads: остання взаємодія", "GET", "/api/crm/leads?sort=last_interaction&direction=desc"),
    ("Leads: наступна дія", "GET", "/api/crm/leads?sort=next_action&direction=asc"),
    ("Leads: пошук за назвою", "GET", "/api/crm/leads?q=%D0%BA%D0%B0%D0%B2"),
    ("Leads: пошук за телефоном", "GET", "/api/crm/leads?q=0670001"),
    ("Leads: статус сайту", "GET", "/api/crm/leads?website_status=MANUAL_CONFIRMED_NO_WEBSITE"),
    ("Leads: є телефон", "GET", "/api/crm/leads?contact=phone"),
    ("Leads: прострочені дії", "GET", "/api/crm/leads?action=overdue"),
    ("Leads: давня взаємодія", "GET", "/api/crm/leads?interaction=stale"),
    ("Leads: місто + статус", "GET", "/api/crm/leads?city=%D0%9B%D1%8C%D0%B2%D1%96%D0%B2&crm_status=IN_WORK"),
    ("Leads: id за фільтром", "GET", "/api/crm/leads/ids?contact=phone"),
    ("Leads: список міст", "GET", "/api/crm/cities"),
    ("Картка ліда", "GET", "/api/crm/leads/{lead}"),
    ("Заплановані дії", "GET", "/api/crm/reminders?scope=today"),
    ("CRM-підсумок", "GET", "/api/crm/summary"),
    ("Dashboard (сторінка)", "GET", "/"),
    ("Dashboard API", "GET", "/api/dashboard"),
    ("Звіт: увесь час", "GET", "/api/reports?period=all"),
    ("Звіт: 30 днів", "GET", "/api/reports?period=30d"),
    ("Website Verification: список", "GET", "/api/verification/businesses?limit=50"),
    ("Сторінка Leads", "GET", "/leads"),
    ("Сторінка картки", "GET", "/leads/{lead}"),
]
STAGE11 = [
    ("Leads: за оцінкою", "GET", "/api/crm/leads?sort=score&direction=desc"),
    ("Leads: гарячі", "GET", "/api/crm/leads?score_tier=HOT"),
    ("Leads: оцінка від 60", "GET", "/api/crm/leads?score_min=60&sort=score&direction=desc"),
    ("Leads: мітка", "GET", "/api/crm/leads?tag=1"),
    ("Швидкий пошук (Ctrl+K)", "GET", "/api/crm/quick-search?q=%D0%BA%D0%B0%D0%B2"),
    ("Збережені вигляди з лічильниками", "GET", "/api/crm/views?counts=true"),
    ("Мітки з лічильниками", "GET", "/api/crm/tags"),
    ("Оцінка: стан", "GET", "/api/scoring/status"),
    ("Резервні копії: список", "GET", "/api/backups"),
    # 11.2–11.6 (on an older database these answer 503 schema_outdated quickly)
    ("Кампанії пошуку", "GET", "/api/campaigns"),
    ("Покриття пошуку", "GET", "/api/coverage"),
    ("Імпорти", "GET", "/api/imports"),
    ("Шаблони повідомлень", "GET", "/api/comms/templates"),
    ("Послідовності", "GET", "/api/sequences"),
    ("Сповіщення", "GET", "/api/notifications"),
    ("Мій день API", "GET", "/api/today"),
    ("Сторінка «Мій день»", "GET", "/today"),
    ("Угоди", "GET", "/api/deals"),
    ("Комерційні пропозиції", "GET", "/api/proposals"),
    ("Демо-сайти: список", "GET", "/api/demo-studio/demos"),
    ("Публічні сторінки", "GET", "/api/publishing/publications"),
    ("Відгуки клієнтів", "GET", "/api/feedback"),
    ("Аналітика: 30 днів", "GET", "/api/analytics?period=30d"),
    ("Аналітика: увесь час", "GET", "/api/analytics?period=all"),
    ("Аналітика: місто", "GET", "/api/analytics?period=all&city=%D0%9B%D1%8C%D0%B2%D1%96%D0%B2"),
    ("Сторінка аналітики", "GET", "/reports/analytics"),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--stage", choices=("base", "all"), default="all")
    args = parser.parse_args()
    if not args.path.exists():
        print(f"Немає файла {args.path}", file=sys.stderr)
        return 2
    temp = tempfile.mkdtemp(prefix="ps-perf-")
    os.environ.update({
        "DATABASE_URL": f"sqlite:///{args.path.resolve().as_posix()}",
        "STORAGE_DIR": str(Path(temp) / "storage"), "LOG_DIR": str(Path(temp) / "logs"),
        "WORKER_ENABLED": "false", "BACKUP_AUTO": "false", "LOG_LEVEL": "WARNING",
    })
    from fastapi.testclient import TestClient

    from app.main import create_app

    checks = BASE + (STAGE11 if args.stage == "all" else [])
    with TestClient(create_app()) as client:
        lead = client.get("/api/crm/leads?limit=1").json()["items"][0]["id"]
        print(f"{'Запит':44} {'медіана, мс':>12} {'макс., мс':>10}  статус")
        for label, method, path in checks:
            url = path.format(lead=lead)
            times, status = [], None
            for _ in range(max(1, args.repeat)):
                started = time.perf_counter()
                response = client.request(method, url)
                times.append((time.perf_counter() - started) * 1000)
                status = response.status_code
            print(f"{label:44} {statistics.median(times):12.1f} {max(times):10.1f}  {status}")
        started = time.perf_counter()
        response = client.post("/api/exports/leads?mode=filtered", json={
            "mode": "filtered", "columns": None, "sheets": None})
        print(f"{'Excel: усі ліди (експорт)':44} {(time.perf_counter() - started) * 1000:12.1f}"
              f" {'':10}  {response.status_code}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
