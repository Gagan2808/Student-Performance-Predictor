"""Platform settings that admins change at runtime (stored in the database)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .models import AppSetting

DEFAULTS: dict[str, object] = {
    "registration_open": True,
    "announcement": "",
    "allow_account_deletion": True,
    # App downloads: which platforms are offered on the download page
    "apps_android_enabled": True,
    "apps_windows_enabled": True,
    "apps_macos_enabled": True,
    "apps_pwa_enabled": True,
    "support_email": "",
}


def _parse(key: str, raw: str) -> object:
    if isinstance(DEFAULTS[key], bool):
        return raw == "true"
    return raw


def get_all(db: Session) -> dict[str, object]:
    stored = {row.key: row.value for row in db.query(AppSetting).all()}
    return {k: _parse(k, stored[k]) if k in stored else v for k, v in DEFAULTS.items()}


def get(db: Session, key: str) -> object:
    return get_all(db)[key]


def update(db: Session, changes: dict[str, object]) -> dict[str, object]:
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise KeyError(key)
        raw = ("true" if value else "false") if isinstance(DEFAULTS[key], bool) else str(value)
        row = db.get(AppSetting, key)
        if row:
            row.value = raw
        else:
            db.add(AppSetting(key=key, value=raw))
    db.commit()
    return get_all(db)
