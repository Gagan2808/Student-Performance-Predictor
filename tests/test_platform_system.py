"""Configuration, production safety, the System Doctor and the launcher helpers."""

import os
import shutil
import socket

import pytest
from platform_conftest import configure_env

from student_platform.settings import load_settings, normalize_database_url


def test_database_url_normalisation():
    assert normalize_database_url("postgres://u:p@h:5432/d") == "postgresql+psycopg://u:p@h:5432/d"
    assert normalize_database_url("postgresql://u@h/d") == "postgresql+psycopg://u@h/d"
    assert normalize_database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_empty_values_fall_back_to_defaults(tmp_path):
    s = load_settings({"DATABASE_URL": "", "PORT": "", "SECRET_KEY": "x" * 40}, env_file=tmp_path / "none")
    assert s.database_url.startswith("sqlite:///") and s.port == 8000 and not s.problems


def test_invalid_settings_are_reported_not_crashing(tmp_path):
    s = load_settings({"APP_ENV": "prod", "PORT": "abc", "SECRET_KEY": "short"}, env_file=tmp_path / "none")
    assert any("APP_ENV" in p for p in s.problems)
    assert any("PORT" in p for p in s.problems)
    assert any("SECRET_KEY" in p for p in s.problems)


def test_production_defaults_are_secure(tmp_path):
    s = load_settings(
        {
            "APP_ENV": "production",
            "SECRET_KEY": "k" * 48,
            "DATABASE_URL": "postgres://u:p@db/x",
            "PUBLIC_BASE_URL": "https://students.example.com",
        },
        env_file=tmp_path / "none",
    )
    assert s.cookie_secure and s.host == "0.0.0.0" and not s.problems
    bad = load_settings({"APP_ENV": "production", "SECRET_KEY": "k" * 48}, env_file=tmp_path / "none")
    assert any("PostgreSQL" in p for p in bad.problems) and any("https" in p for p in bad.problems)


def test_production_refuses_to_start_without_secret(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    configure_env(monkeypatch, tmp_path, APP_ENV="production", SECRET_KEY="")
    from student_platform.main import ConfigurationError, create_app

    with pytest.raises(ConfigurationError), TestClient(create_app()):
        pass


def test_production_cookie_is_secure_host_only(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    configure_env(monkeypatch, tmp_path, APP_ENV="production", PUBLIC_BASE_URL="https://x.example.com")
    from student_platform.main import create_app

    with TestClient(create_app(), base_url="https://testserver") as c:
        r = c.post(
            "/api/auth/register",
            json={"email": "p@example.com", "full_name": "P Q", "password": "Prod2026x"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        cookie = r.headers["set-cookie"]
        assert cookie.startswith("__Host-spp_session=") and "Secure" in cookie
        assert "strict-transport-security" in r.headers
        assert c.get("/api/docs").status_code != 200  # API docs hidden in production


# ---- System Doctor -----------------------------------------------------------------------
@pytest.fixture
def fake_project(tmp_path, monkeypatch):
    """A copy of the scripts + train.py in a temp folder, so repairs never touch the real project."""
    from student_platform import doctor

    root = doctor.ROOT_DIR
    proj = tmp_path / "proj"
    proj.mkdir()
    for name in doctor.SCRIPTS + ["train.py", ".gitignore"]:
        shutil.copy2(root / name, proj / name)
    (proj / "src").symlink_to(root / "src")
    monkeypatch.setattr(doctor, "ROOT_DIR", proj)
    return proj


def _by_id(results):
    return {r.id: r for r in results}


def test_doctor_detects_and_repairs_broken_train_py(fake_project):
    from student_platform import doctor

    # Reproduce the reported bug: train.py replaced by the package's internal module.
    shutil.copy2(fake_project / "src" / "student_performance" / "train.py", fake_project / "train.py")
    res = _by_id(doctor.check_cmd())["train_entry"]
    assert res.status == doctor.ERROR and "relative import" in res.explanation
    res.fix.action()
    assert _by_id(doctor.check_cmd())["train_entry"].status == doctor.HEALTHY
    assert list(fake_project.glob("train.py.bak-*")), "the broken file must be kept as a backup"


def test_doctor_repairs_script_line_endings(fake_project):
    from student_platform import doctor

    p = fake_project / "start.bat"
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
    res = _by_id(doctor.check_cmd())["scripts_crlf"]
    assert res.status == doctor.WARNING and not res.fix.risky
    res.fix.action()
    assert _by_id(doctor.check_cmd())["scripts_crlf"].status == doctor.HEALTHY


def test_doctor_full_run_with_repairs(monkeypatch, tmp_path):
    """End to end: missing tables are created, the report contains every category and nothing is faked."""
    from student_platform import doctor

    configure_env(monkeypatch, tmp_path)
    monkeypatch.setattr(doctor, "check_cmd", lambda: [])  # covered above; avoids touching real scripts
    monkeypatch.setattr(doctor, "check_dependencies", lambda: [])
    report = doctor.run_doctor(fix=True, interactive=False)
    ids = {r["id"]: r for r in report["results"]}
    assert ids["db_tables"]["status"] in (doctor.HEALTHY, doctor.FIXED)
    assert ids["auth_flow"]["status"] == doctor.HEALTHY
    assert ids["api_flow"]["status"] == doctor.HEALTHY
    assert ids["csrf"]["status"] == doctor.HEALTHY
    if os.environ.get("TEST_DATABASE_URL"):  # PostgreSQL: provider-managed backups
        assert ids["db_backup"]["status"] == doctor.HEALTHY
    else:  # SQLite: backup was missing -> created -> re-tested
        assert ids["db_backup"]["status"] == doctor.FIXED
    assert report["summary"]["ERROR"] == 0, [r for r in report["results"] if r["status"] == "ERROR"]
    risky_applied = [a for a in report["fixes_applied"] if "pip" in a["fix"]]
    assert not risky_applied  # risky repairs are never applied without confirmation


def test_doctor_reports_unreachable_database(monkeypatch, tmp_path):
    from student_platform import doctor

    configure_env(monkeypatch, tmp_path, DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")
    res = _by_id(doctor.check_database())["db_connect"]
    assert res.status == doctor.ERROR and "DATABASE_URL" in res.solution


# ---- launcher helpers ----------------------------------------------------------------------
def test_launcher_finds_a_free_port_when_busy():
    from student_platform.launcher import find_free_port, port_free

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        busy = s.getsockname()[1]
        assert not port_free("127.0.0.1", busy)
        alt = find_free_port("127.0.0.1", busy)
        assert alt is not None and alt != busy


def test_initial_admin_bootstrap_from_environment(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    configure_env(monkeypatch, tmp_path, INITIAL_ADMIN_EMAIL="Boss@Example.com", INITIAL_ADMIN_PASSWORD="Bootstrap2026")
    from student_platform.main import create_app

    with TestClient(create_app()) as c:
        r = c.post(
            "/api/auth/login",
            json={"email": "boss@example.com", "password": "Bootstrap2026"},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        assert r.status_code == 200 and r.json()["role"] == "admin"
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "weak")  # ignored once an admin exists / when weak
    with TestClient(create_app()) as c:
        assert c.get("/api/health").status_code == 200


def test_doctor_self_tests_pass_in_production_mode(monkeypatch, tmp_path):
    """Regression: secure cookies + no .env/scripts on a cloud host must not be reported as errors."""
    from student_platform import doctor

    configure_env(monkeypatch, tmp_path, APP_ENV="production", PUBLIC_BASE_URL="https://x.example.com")
    with doctor._in_process_client() as c:
        results = {r.id: r for r in doctor.check_backend_frontend_api_auth(c)}
    assert results["auth_flow"].status == doctor.HEALTHY, results["auth_flow"].message
    assert results["api_flow"].status == doctor.HEALTHY, results["api_flow"].message
    cmd = {r.id: r for r in doctor.check_cmd()}
    assert cmd["scripts_present"].status == doctor.HEALTHY
    cfg = {r.id: r for r in doctor.check_configuration()}
    assert cfg["env_file"].status == doctor.HEALTHY
