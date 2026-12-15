"""Settings of the public demo server: environment variables and the project's .env.

Read with the standard library only (no app.core.config: this process must not load the
main app). The names are the ones the main app uses, so one .env configures both:
PUBLIC_SITE_DIR (default STORAGE_DIR/public_site), PUBLIC_DEMO_HOST (127.0.0.1),
PUBLIC_DEMO_PORT (8790), PUBLIC_FEEDBACK_ENABLED (true); PORT is read only to refuse
starting on the main app's port. Environment variables win over .env, as in the app.
"""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

BASE_DIR = Path(__file__).resolve().parents[2]
TRUE = ("1", "true", "yes", "on")
FALSE = ("0", "false", "no", "off")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class PublicConfig:
    site_dir: Path
    host: str = "127.0.0.1"
    port: int = 8790
    feedback_enabled: bool = True
    main_port: int = 8000


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of a .env file (comments, blank lines and quotes handled)."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key.strip().upper()] = value
    return values


def _path(value: Optional[str], default: Path) -> Path:
    value = (value or "").strip()
    if not value:
        return default
    path = Path(value)
    return path if path.is_absolute() else (BASE_DIR / path).resolve()


def _int(values: Mapping[str, str], key: str, default: int) -> int:
    raw = values.get(key)
    if raw in (None, ""):
        return default
    try:
        number = int(raw)
    except ValueError:
        raise ConfigError(f"{key} має бути числом") from None
    if not 0 < number < 65536:
        raise ConfigError(f"{key} має бути від 1 до 65535")
    return number


def _bool(values: Mapping[str, str], key: str, default: bool) -> bool:
    raw = (values.get(key) or "").strip().lower()
    if not raw:
        return default
    if raw in TRUE:
        return True
    if raw in FALSE:
        return False
    raise ConfigError(f"{key} має бути true або false")


def load(environ: Optional[Mapping[str, str]] = None,
         env_file: Optional[Path] = None) -> PublicConfig:
    values = read_env_file(env_file or BASE_DIR / ".env")
    values.update({k.upper(): v for k, v in (os.environ if environ is None
                                              else environ).items()})
    storage = _path(values.get("STORAGE_DIR"), BASE_DIR / "storage")
    config = PublicConfig(
        site_dir=_path(values.get("PUBLIC_SITE_DIR"), storage / "public_site"),
        host=(values.get("PUBLIC_DEMO_HOST") or "127.0.0.1").strip(),
        port=_int(values, "PUBLIC_DEMO_PORT", 8790),
        feedback_enabled=_bool(values, "PUBLIC_FEEDBACK_ENABLED", True),
        main_port=_int(values, "PORT", 8000),
    )
    if config.port == config.main_port:
        raise ConfigError("PUBLIC_DEMO_PORT збігається з портом застосунку (PORT): публічний "
                          "сервер має працювати на окремому порту")
    return config
