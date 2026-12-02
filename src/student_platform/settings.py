"""Environment-based configuration.

Values come from real environment variables first, then from a ``.env`` file in
the project root (never committed). ``.env.example`` documents every option.
Development and production are separated by ``APP_ENV``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT_DIR / ".env"
VALID_ENVS = ("development", "production", "test")
INSECURE_SECRETS = {"", "change-me", "changeme", "secret", "dev", "replace-with-a-long-random-string"}


def read_env_file(path: Path | None = None) -> dict[str, str]:
    """Parse a simple KEY=VALUE file (comments and blank lines ignored)."""
    path = path or ENV_FILE  # looked up at call time so tests can point it elsewhere
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def normalize_database_url(url: str) -> str:
    """Hosting providers often hand out ``postgres://`` URLs; SQLAlchemy needs a driver."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


@dataclass(frozen=True)
class Settings:
    env: str = "development"
    secret_key: str = ""
    database_url: str = ""
    host: str = "127.0.0.1"
    port: int = 8000
    public_base_url: str = ""
    session_hours: int = 12
    cookie_secure: bool = False
    log_level: str = "INFO"
    log_dir: Path = field(default_factory=lambda: ROOT_DIR / "logs")
    backup_dir: Path = field(default_factory=lambda: ROOT_DIR / "backups")
    releases_dir: Path = field(default_factory=lambda: ROOT_DIR / "instance" / "releases")
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    workers: int = 1
    problems: tuple[str, ...] = ()

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)


def load_settings(environ: dict[str, str] | None = None, env_file: Path | None = None) -> Settings:
    """Build settings and collect configuration problems (never raises)."""
    file_values = read_env_file(env_file)
    source = {**file_values, **(environ if environ is not None else os.environ)}

    def get(key: str, default: str = "") -> str:
        value = source.get(key, "")
        return default if value.strip() == "" else value.strip()  # empty means "use the default"

    problems: list[str] = []
    env = get("APP_ENV", "development").strip().lower()
    if env not in VALID_ENVS:
        problems.append(f"APP_ENV must be one of {', '.join(VALID_ENVS)} (got '{env}').")
        env = "development"

    secret = get("SECRET_KEY")
    if secret in INSECURE_SECRETS or len(secret) < 32:
        problems.append("SECRET_KEY is missing or too short (needs at least 32 random characters).")

    def to_int(key: str, default: int, lo: int, hi: int) -> int:
        raw = get(key, str(default))
        try:
            value = int(raw)
        except ValueError:
            problems.append(f"{key} must be a whole number (got '{raw}').")
            return default
        if not lo <= value <= hi:
            problems.append(f"{key} must be between {lo} and {hi} (got {value}).")
            return default
        return value

    port = to_int("PORT", 8000, 1, 65535)
    host = get("HOST", "0.0.0.0" if env == "production" else "127.0.0.1")
    instance = ROOT_DIR / "instance"
    database_url = normalize_database_url(get("DATABASE_URL", f"sqlite:///{(instance / 'platform.db').as_posix()}"))
    if env == "production" and database_url.startswith("sqlite"):
        problems.append("Production should use PostgreSQL (DATABASE_URL); SQLite data is lost on most cloud hosts.")

    public_base_url = get("PUBLIC_BASE_URL", f"http://localhost:{port}").rstrip("/")
    if env == "production" and not public_base_url.startswith("https://"):
        problems.append("PUBLIC_BASE_URL should start with https:// in production.")

    smtp_host = get("SMTP_HOST")
    smtp_from = get("SMTP_FROM")
    if smtp_host and not smtp_from:
        problems.append("SMTP_FROM is required when SMTP_HOST is set.")

    log_dir = Path(get("LOG_DIR", str(ROOT_DIR / "logs")))
    backup_dir = Path(get("BACKUP_DIR", str(ROOT_DIR / "backups")))
    releases_dir = Path(get("RELEASES_DIR", str(ROOT_DIR / "instance" / "releases")))

    return Settings(
        env=env,
        secret_key=secret,
        database_url=database_url,
        host=host,
        port=port,
        public_base_url=public_base_url,
        session_hours=to_int("SESSION_HOURS", 12, 1, 24 * 30),
        cookie_secure=_bool(get("COOKIE_SECURE"), env == "production"),
        log_level=get("LOG_LEVEL", "INFO").upper(),
        log_dir=log_dir if log_dir.is_absolute() else ROOT_DIR / log_dir,
        backup_dir=backup_dir if backup_dir.is_absolute() else ROOT_DIR / backup_dir,
        releases_dir=releases_dir if releases_dir.is_absolute() else ROOT_DIR / releases_dir,
        smtp_host=smtp_host,
        smtp_port=to_int("SMTP_PORT", 587, 1, 65535),
        smtp_user=get("SMTP_USER"),
        smtp_password=get("SMTP_PASSWORD"),
        smtp_from=smtp_from,
        smtp_starttls=_bool(get("SMTP_STARTTLS"), True),
        workers=to_int("WEB_CONCURRENCY", 1, 1, 32),
        problems=tuple(problems),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
