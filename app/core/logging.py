"""Logging setup: console + rotating file. Safe to call repeatedly.

Client link tokens (/p/{token}, stage 10) never reach a log: our handlers and the
uvicorn access logger get a filter that replaces the token with "***".
"""
import logging
import re
from logging.handlers import RotatingFileHandler

from app.core.config import Settings

_MARKER = "_prospect_handler"
_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_TOKEN_PATH = re.compile(r"/p/[^/?#\s\"']+")


def redact(text: str) -> str:
    """/p/<token>/... -> /p/***/... (paths and full request lines)."""
    return _TOKEN_PATH.sub("/p/***", text) if "/p/" in text else text


def _redact_arg(value):
    """A log argument without tokens; other values (numbers, ...) stay as they are."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    text = str(value)            # httpx.URL and the like
    return redact(text) if "/p/" in text else value


class RedactTokens(logging.Filter):
    """Removes client link tokens from the message and its arguments.

    The arguments keep their shape: formatters such as uvicorn's access log unpack
    record.args (client, method, path, version, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # a broken format string: leave it to the logging module
            return True
        if "/p/" not in message:
            return True
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact_arg(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: _redact_arg(arg) for key, arg in record.args.items()}
        try:
            still = _TOKEN_PATH.search(record.getMessage().replace("/p/***", ""))
        except Exception:
            still = True
        if still:  # a token hidden in some other form: keep only the redacted text
            record.msg, record.args = redact(message), None
        return True


_FILTER = RedactTokens()


def _remove_own_handlers(root: logging.Logger) -> None:
    for handler in list(root.handlers):
        if getattr(handler, _MARKER, False):
            root.removeHandler(handler)
            handler.close()


def setup_logging(settings: Settings) -> None:
    log_dir = settings.effective_log_dir
    log_dir.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(settings.log_level)
    _remove_own_handlers(root)

    formatter = logging.Formatter(_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.addFilter(_FILTER)
    setattr(console, _MARKER, True)
    root.addHandler(console)

    file_handler = RotatingFileHandler(
        log_dir / "app.log",
        maxBytes=5_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(_FILTER)
    setattr(file_handler, _MARKER, True)
    root.addHandler(file_handler)

    # httpx logs every request URL at INFO, and a Telegram Bot API URL contains the bot
    # token: only their warnings and errors reach our logs (whatever LOG_LEVEL is).
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)

    # uvicorn writes the access log with its own handler: filter that logger itself.
    for name in ("uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        if _FILTER not in logger.filters:
            logger.addFilter(_FILTER)


def shutdown_logging() -> None:
    _remove_own_handlers(logging.getLogger())

