"""Shared fixtures for the web-platform tests (imported by tests/conftest.py)."""

import os
import re
import secrets

import pytest

H = {"X-Requested-With": "XMLHttpRequest"}
SAMPLE = {
    "study_hours_per_week": 12,
    "attendance_pct": 85,
    "previous_score": 65,
    "sleep_hours": 7,
    "assignments_completed_pct": 80,
    "tutoring_sessions_per_month": 1,
    "parental_education": "High School",
    "motivation_level": "Medium",
    "internet_access": "Yes",
    "extracurricular": "No",
}


def configure_env(monkeypatch, tmp_path, **overrides):
    """Point the platform at a throwaway database/log folder and ignore any real .env file."""
    from student_platform import db as dbmod
    from student_platform import settings as settings_mod
    from student_platform.security import limiter

    # Set TEST_DATABASE_URL (e.g. a PostgreSQL URL) to run the suite against a real server database.
    env = {
        "APP_ENV": "test",
        "SECRET_KEY": secrets.token_urlsafe(40),
        "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        "LOG_DIR": str(tmp_path / "logs"),
        "BACKUP_DIR": str(tmp_path / "backups"),
        "RELEASES_DIR": str(tmp_path / "releases"),
        "PUBLIC_BASE_URL": "http://testserver",
        **overrides,
    }
    for key in ("SMTP_HOST", "SMTP_FROM", "COOKIE_SECURE", "PORT", "HOST"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(settings_mod, "ENV_FILE", tmp_path / "no.env")
    settings_mod.reset_settings_cache()
    dbmod.reset_engine()
    limiter.reset()
    if os.environ.get("TEST_DATABASE_URL") and "DATABASE_URL" not in overrides:
        from student_platform import models  # noqa: F401

        dbmod.Base.metadata.drop_all(dbmod.get_engine())  # every test starts from empty tables
        dbmod.reset_engine()


@pytest.fixture
def client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    configure_env(monkeypatch, tmp_path)
    from student_platform.main import create_app

    with TestClient(create_app()) as c:
        c.tmp_path = tmp_path
        yield c
    from student_platform import db as dbmod
    from student_platform import settings as settings_mod

    dbmod.reset_engine()
    settings_mod.reset_settings_cache()


def register(client, email="asha@example.com", name="Asha Kumar", password="Learning2026", **extra):
    return client.post(
        "/api/auth/register", json={"email": email, "full_name": name, "password": password, **extra}, headers=H
    )


def login(client, email, password="Learning2026"):
    return client.post("/api/auth/login", json={"email": email, "password": password}, headers=H)


def logout(client):
    return client.post("/api/auth/logout", headers=H)


def make_admin(email="admin@example.com", password="AdminPass2026"):
    from student_platform.cli import create_admin

    return create_admin(email, "Priya Admin", password)


def reset_link_token(tmp_path) -> str:
    text = (tmp_path / "logs" / "outbox.log").read_text(encoding="utf-8")
    return re.findall(r"token=([\w-]+)", text)[-1]
