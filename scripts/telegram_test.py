"""Send one test message to Telegram through the app's TelegramChannel.

Run from the project folder:
    .\\.venv\\Scripts\\python.exe scripts\\telegram_test.py

The keys come from the app settings, exactly as the running app gets them
(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env). The token is never printed.
"""
import logging
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models.sequences import Notification, NotificationKind  # noqa: E402
from app.services.notify.telegram import TelegramChannel  # noqa: E402


def main() -> int:
    # Only warnings: httpx logs the request URL (with the token) at INFO.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    settings = get_settings()
    missing = [name for name, value in (("TELEGRAM_BOT_TOKEN", settings.telegram_bot_token),
                                        ("TELEGRAM_CHAT_ID", settings.telegram_chat_id))
               if not value]
    if missing:
        print(f"Не надіслано: у .env не задано {', '.join(missing)}")
        return 1

    # Remember Telegram's answer to explain a failure. Its "description" never has the
    # token; the request URL does, so it is never printed.
    answers: list[httpx.Response] = []

    def keep(response: httpx.Response) -> None:
        response.read()
        answers.append(response)

    client = httpx.Client(timeout=5, event_hooks={"response": [keep]})
    channel = TelegramChannel(settings.telegram_bot_token, settings.telegram_chat_id, client)
    item = Notification(kind=NotificationKind.CAMPAIGN,
                        title="PROSPECT STUDIO: тестове повідомлення",
                        body=f"Перевірка зв'язку, {datetime.now():%Y-%m-%d %H:%M}")
    if channel.deliver(item):
        print("Надіслано")
        return 0
    if not answers:
        print("Не надіслано: Telegram не відповів (немає інтернету або таймаут 5 с)")
        return 1
    answer = answers[-1]
    try:
        description = answer.json().get("description", "")
    except ValueError:
        description = ""
    print(f"Не надіслано: Telegram відповів {answer.status_code} {description}".rstrip())
    if answer.status_code == 401:
        print("Підказка: перевір TELEGRAM_BOT_TOKEN")
    elif answer.status_code in (400, 403):
        print("Підказка: перевір TELEGRAM_CHAT_ID і що ти натиснув Start у чаті з ботом")
    return 1


if __name__ == "__main__":
    sys.exit(main())
