"""Database backups.

SQLite: consistent online copy with sqlite3's backup API.
PostgreSQL: ``pg_dump`` if it is installed; managed hosts also keep their own daily backups.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from .settings import get_settings

NAME_RE = re.compile(r"^backup-\d{8}-\d{6}\.(db|sql)$")


def create_backup(keep: int = 14) -> Path:
    settings = get_settings()
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    if settings.is_sqlite:
        source = settings.database_url.split("///", 1)[-1]
        target = settings.backup_dir / f"backup-{stamp}.db"
        with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
            src.backup(dst)
    else:
        pg_dump = shutil.which("pg_dump")
        if not pg_dump:
            raise RuntimeError(
                "pg_dump is not installed on this server. Use your database provider's automatic backups "
                "or run pg_dump from another machine (see docs/DEPLOYMENT.md)."
            )
        target = settings.backup_dir / f"backup-{stamp}.sql"
        url = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
        with open(target, "wb") as fh:
            subprocess.run([pg_dump, "--no-owner", "--dbname", url], stdout=fh, check=True, timeout=600)
    _prune(settings.backup_dir, keep)
    return target


def _prune(folder: Path, keep: int) -> None:
    backups = sorted(list_backups(folder), key=lambda b: b["name"], reverse=True)
    for old in backups[keep:]:
        (folder / old["name"]).unlink(missing_ok=True)


def list_backups(folder: Path | None = None) -> list[dict]:
    folder = folder or get_settings().backup_dir
    if not folder.exists():
        return []
    items = [
        {"name": p.name, "size_bytes": p.stat().st_size}
        for p in folder.iterdir()
        if p.is_file() and NAME_RE.match(p.name)
    ]
    return sorted(items, key=lambda b: b["name"], reverse=True)


def backup_path(name: str) -> Path | None:
    """Resolve a backup by name, refusing anything that isn't a backup file (no path traversal)."""
    if not NAME_RE.match(name):
        return None
    path = get_settings().backup_dir / name
    return path if path.is_file() else None
