"""Application logging: console plus a rotating file the admin panel can read."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .settings import get_settings

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
LOG_LINE = re.compile(r"^(?P<time>\S+ \S+) \| (?P<level>\w+)\s*\| (?P<logger>\S+) \| (?P<message>.*)$")
LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
_configured_dir: Path | None = None


def log_file() -> Path:
    return get_settings().log_dir / "app.log"


def configure_logging() -> None:
    """Idempotent; reconfigures if the log folder changed (e.g. between test runs)."""
    global _configured_dir
    settings = get_settings()
    if _configured_dir == settings.log_dir:
        return
    logger = logging.getLogger("student_platform")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.setLevel(settings.log_level if settings.log_level in LEVELS else "INFO")
    logger.propagate = False
    formatter = logging.Formatter(LOG_FORMAT, "%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)
    try:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(log_file(), maxBytes=2_000_000, backupCount=5, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError as exc:  # read-only filesystem on some hosts: keep console logging only
        logger.warning("File logging disabled: %s", exc)
    _configured_dir = settings.log_dir


def read_log_entries(min_level: str = "WARNING", limit: int = 200) -> list[dict]:
    """Return the newest log entries at or above ``min_level`` (newest first)."""
    path = log_file()
    if not path.exists():
        return []
    threshold = LEVELS.get(min_level.upper(), 30)
    entries: list[dict] = []
    current: dict | None = None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-5000:]
    for line in lines:
        match = LOG_LINE.match(line)
        if match:
            if current:
                entries.append(current)
            current = match.groupdict()
        elif current:  # traceback continuation lines
            current["message"] += "\n" + line
    if current:
        entries.append(current)
    filtered = [e for e in entries if LEVELS.get(e["level"], 0) >= threshold]
    return list(reversed(filtered))[:limit]
