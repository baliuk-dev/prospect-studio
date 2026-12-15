"""Application settings loaded from environment variables and the .env file."""
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

BASE_DIR = Path(__file__).resolve().parents[2]

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "PROSPECT STUDIO"
    app_version: str = "2.2.0"
    debug: bool = False
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    # Stage 11.7: extra host names the app may be opened by (comma-separated), besides
    # localhost, IP addresses, HOST and the host of PUBLIC_BASE_URL; "*" turns the check off.
    allowed_hosts: str = ""

    database_url: Optional[str] = None
    storage_dir: Path = BASE_DIR / "storage"
    log_dir: Optional[Path] = None
    log_level: LogLevel = "INFO"
    sql_echo: bool = False

    geo_max_upload_mb: int = Field(default=50, ge=1, le=500)

    # Background worker (DB-backed job queue).
    worker_enabled: bool = True
    worker_concurrency: int = Field(default=1, ge=1, le=4)
    worker_poll_seconds: float = Field(default=2.0, ge=0.2, le=60)
    job_heartbeat_seconds: int = Field(default=10, ge=1, le=300)
    job_stale_seconds: int = Field(default=60, ge=5, le=3600)

    # OpenStreetMap Overpass API.
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    overpass_timeout_seconds: int = Field(default=180, ge=10, le=900)
    overpass_max_retries: int = Field(default=4, ge=0, le=10)
    overpass_min_interval_seconds: float = Field(default=3.0, ge=0, le=120)
    overpass_max_response_mb: int = Field(default=64, ge=1, le=512)
    overpass_user_agent: str = "PROSPECT-STUDIO/0.5 (local lead research tool)"

    # Discovery and deduplication.
    discovery_max_units: int = Field(default=2000, ge=1, le=100000)
    dedup_distance_m: int = Field(default=150, ge=10, le=5000)

    # Website verification (stage 6). Every request goes through the SSRF-safe fetcher.
    verification_http_timeout_seconds: float = Field(default=10.0, ge=1, le=120)
    verification_dns_timeout_seconds: float = Field(default=5.0, ge=0.5, le=60)
    verification_max_redirects: int = Field(default=5, ge=0, le=20)
    verification_max_response_kb: int = Field(default=1024, ge=16, le=20480)
    verification_min_interval_seconds: float = Field(default=0.5, ge=0, le=60)
    verification_max_probes: int = Field(default=8, ge=1, le=50)
    verification_user_agent: str = "PROSPECT-STUDIO/0.6 (local lead research tool)"
    verification_respect_robots: bool = True
    # Ports allowed in fetched URLs (comma separated).
    verification_allowed_ports: str = "80,443,8080,8443"
    # Probe domains made from the transliterated business name (DNS first, then HTTP).
    verification_domain_guessing: bool = True
    verification_guess_tlds: str = "com.ua,ua,com"
    verification_max_guesses: int = Field(default=6, ge=0, le=30)
    # Extra domains for URL classification (comma separated, added to the built-in lists).
    verification_extra_social_domains: str = ""
    verification_extra_directory_domains: str = ""
    verification_extra_map_domains: str = ""

    # Contact collection (stage 6). Uses the verification fetcher limits above.
    # Pages read from a confirmed website: the start page + linked contact/about pages.
    contacts_max_pages: int = Field(default=3, ge=1, le=10)
    # Contacts of one type kept from one website collection (chains list many branches).
    contacts_max_per_type: int = Field(default=10, ge=1, le=50)

    # Excel export (stage 8): most leads in one file. A larger selection asks to narrow
    # the filters (Excel itself allows ~1 million rows; memory and time grow with it).
    export_max_leads: int = Field(default=100000, ge=100, le=1000000)

    # Demo Studio (stage 9): the largest uploaded image (PNG / JPEG / WebP / GIF).
    demo_max_upload_mb: int = Field(default=5, ge=1, le=50)
    # Demo Studio (stage 10): saved versions kept per demo (the oldest are removed).
    demo_max_versions: int = Field(default=30, ge=5, le=200)
    # Demo Studio (stage 11.5): uploaded photos are turned upright and scaled down to this
    # longer side when Pillow is installed (no-op without it; see demo_studio/optimize.py).
    demo_optimize_photos: bool = True
    demo_photo_max_px: int = Field(default=1920, ge=320, le=8000)
    # Optional external address of the app for client links (/p/{token}), e.g.
    # https://demo.example.com. Empty = links use the local address the app is opened by;
    # the app is never exposed to the network automatically.
    public_base_url: Optional[str] = None
    # Stage 11.6: the separate public demo server (python -m app.public_server, run_public.bat)
    # serves only the published demos from PUBLIC_SITE_DIR (default storage/public_site) and
    # keeps client feedback in its own small file there; it never opens the CRM database.
    # PUBLIC_DEMO_BASE_URL is the address clients open (e.g. a tunnel to that server only,
    # https://name.trycloudflare.com); empty = links show the local address of the server.
    public_site_dir: Optional[Path] = None
    public_demo_host: str = "127.0.0.1"
    public_demo_port: int = Field(default=8790, ge=1, le=65535)
    public_demo_base_url: Optional[str] = None
    public_feedback_enabled: bool = True

    # Backups (stage 11.1): ZIP archives in storage/backups (database + uploaded photos).
    # Automatic daily backup while the app runs; before every migration (alembic upgrade)
    # a backup of the database is made automatically (BACKUP_BEFORE_MIGRATION=false skips
    # it, not recommended). Manual backups are never removed automatically.
    backup_auto: bool = True
    backup_interval_hours: int = Field(default=24, ge=1, le=168)
    backup_keep_daily: int = Field(default=14, ge=1, le=365)
    backup_keep_pre_migration: int = Field(default=10, ge=1, le=100)
    backup_keep_pre_restore: int = Field(default=5, ge=1, le=100)
    backup_include_uploads: bool = True
    backup_before_migration: bool = True
    backup_max_upload_mb: int = Field(default=2048, ge=10, le=20480)

    # Lead scoring (stage 11.1): recalculate stale scores in a background thread.
    scoring_background: bool = True

    # Search automation (stage 11.2): the campaign pipeline (search -> website check ->
    # score) is advanced by a background thread while the job worker is on; imports of
    # CSV / Excel files (size and row limits of one file).
    campaigns_background: bool = True
    campaign_poll_seconds: float = Field(default=15.0, ge=1, le=600)
    import_max_mb: int = Field(default=10, ge=1, le=100)
    import_max_rows: int = Field(default=10000, ge=10, le=100000)

    # Stage 11.4: sequences and notifications. The scanner (a background thread, only with
    # the worker) turns due steps and reminders into notifications; the browser polls them.
    notifications_background: bool = True
    notify_scan_seconds: float = Field(default=60.0, ge=5, le=3600)
    notify_poll_seconds: int = Field(default=60, ge=10, le=600)
    # Campaign reports to Telegram (both set = on): a bot token from @BotFather and the
    # id of the chat the bot writes to.
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    # Hour (local time of this computer) when a step "in N days" becomes due.
    sequence_step_hour: int = Field(default=9, ge=0, le=23)

    # Web search provider for "name + city" candidate search. "none" = not configured:
    # no free search API is assumed; without a provider absence of a site stays UNCERTAIN.
    search_provider: Literal["none"] = "none"

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value):
        return value.upper() if isinstance(value, str) else value

    @field_validator("public_base_url", mode="before")
    @classmethod
    def _check_public_base_url(cls, value):
        if value is None:
            return None
        text = str(value).strip().rstrip("/")
        if not text:
            return None
        parts = urlsplit(text)
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.query \
                or parts.fragment or "@" in parts.netloc:
            raise ValueError("PUBLIC_BASE_URL має бути адресою http(s)://host[:port][/path] "
                             "без параметрів, наприклад https://demo.example.com")
        return text

    @field_validator("public_demo_base_url", mode="before")
    @classmethod
    def _check_public_demo_base_url(cls, value):
        if value is None:
            return None
        text = str(value).strip().rstrip("/")
        if not text:
            return None
        if not valid_base_url(text):
            raise ValueError("PUBLIC_DEMO_BASE_URL має бути адресою http(s)://host[:port][/path] "
                             "без параметрів, наприклад https://demo.example.com")
        return text

    @field_validator("public_site_dir", mode="before")
    @classmethod
    def _blank_site_dir(cls, value):
        # PUBLIC_SITE_DIR= (empty, as in .env.example) means the default folder, exactly as
        # the public server reads it; Path("") would silently be the project folder.
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @field_validator("storage_dir", "log_dir", "public_site_dir", mode="after")
    @classmethod
    def _make_absolute(cls, value: Optional[Path]) -> Optional[Path]:
        if value is None:
            return None
        return value if value.is_absolute() else (BASE_DIR / value).resolve()

    @property
    def effective_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.storage_dir / 'prospect.db').as_posix()}"

    @staticmethod
    def _split(value: str) -> list[str]:
        return [item.strip().lower() for item in value.split(",") if item.strip()]

    @property
    def verification_ports(self) -> frozenset[int]:
        ports = set()
        for item in self._split(self.verification_allowed_ports):
            if item.isdigit() and 0 < int(item) < 65536:
                ports.add(int(item))
        return frozenset(ports or {80, 443})

    @property
    def verification_tlds(self) -> list[str]:
        return [item.lstrip(".") for item in self._split(self.verification_guess_tlds)]

    @property
    def effective_log_dir(self) -> Path:
        return self.log_dir or (self.storage_dir / "logs")

    @property
    def effective_public_site_dir(self) -> Path:
        """Folder shared with the public demo server (stage 11.6)."""
        return self.public_site_dir or (self.storage_dir / "public_site")

    @property
    def demos_dir(self) -> Path:
        return self.storage_dir / "demos"

    @property
    def uploads_dir(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        return self.storage_dir / "exports"

    @property
    def backups_dir(self) -> Path:
        return self.storage_dir / "backups"

    @property
    def imports_dir(self) -> Path:
        """Uploaded import files (stage 11.2), created when the first file arrives."""
        return self.storage_dir / "imports"

    @property
    def sqlite_path(self) -> Optional[Path]:
        """The SQLite database file, None for another database or an in-memory one."""
        url = make_url(self.effective_database_url)
        if not url.drivername.startswith("sqlite") or url.database in (None, "", ":memory:"):
            return None
        return Path(url.database).resolve()

    def ensure_directories(self) -> None:
        """Create storage folders and the parent folder of a SQLite file."""
        for directory in (
            self.storage_dir,
            self.demos_dir,
            self.uploads_dir,
            self.exports_dir,
            self.backups_dir,
            self.effective_log_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

        url = make_url(self.effective_database_url)
        if url.drivername.startswith("sqlite") and url.database not in (None, "", ":memory:"):
            Path(url.database).parent.mkdir(parents=True, exist_ok=True)


def valid_base_url(text: str) -> bool:
    """An http(s) address without credentials, query or fragment."""
    parts = urlsplit(text)
    return (parts.scheme in ("http", "https") and bool(parts.netloc) and not parts.query
            and not parts.fragment and "@" not in parts.netloc)


@lru_cache
def get_settings() -> Settings:
    return Settings()

