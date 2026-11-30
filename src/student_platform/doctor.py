"""STUDENT SYSTEM DOCTOR - automatic health check and repair.

    python -m student_platform.doctor            check only
    python -m student_platform.doctor --fix      check, repair safe problems, ask before risky ones
    python -m student_platform.doctor --fix --yes   also apply risky repairs without asking
    python -m student_platform.doctor --json     machine-readable report

Every check runs a real test. A check is HEALTHY only if that test passed.
Statuses: HEALTHY, WARNING, ERROR, FIXED (was a problem, repaired, and re-tested OK).
The doctor is rule-based: each rule knows its explanation and its repair.
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
HEALTHY, WARNING, ERROR, FIXED = "HEALTHY", "WARNING", "ERROR", "FIXED"
CATEGORIES = [
    "Frontend",
    "Backend",
    "Database",
    "API",
    "CMD & scripts",
    "Dependencies",
    "Configuration",
    "Port",
    "Authentication",
    "Security",
    "Performance",
    "Machine learning",
]
SCRIPTS = ["setup.bat", "start.bat", "stop.bat", "restart.bat", "health-check.bat"]
CANONICAL_TRAIN_PY = '''"""Convenience entry point: `python train.py` trains and saves both models."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from student_performance.train import main

if __name__ == "__main__":
    main()
'''


@dataclass
class Fix:
    description: str
    action: Callable[[], str]
    risky: bool = False


@dataclass
class Result:
    id: str
    category: str
    name: str
    status: str
    message: str
    explanation: str = ""
    solution: str = ""
    fix: Fix | None = field(default=None, repr=False)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("fix")
        d["auto_fix"] = None if self.fix is None else {"description": self.fix.description, "risky": self.fix.risky}
        return d


def ok(id_, cat, name, msg):
    return Result(id_, cat, name, HEALTHY, msg)


def problem(id_, cat, name, status, msg, explanation, solution, fix=None):
    return Result(id_, cat, name, status, msg, explanation, solution, fix)


# ---------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------
def _settings():
    from .settings import load_settings

    return load_settings()


def _requirements() -> list[str]:
    path = ROOT_DIR / "requirements.txt"
    if not path.exists():
        return []
    reqs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            reqs.append(line)
    return reqs


def _set_env_value(key: str, value: str) -> None:
    from .settings import ENV_FILE, reset_settings_cache

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    out, done = [], False
    for line in lines:
        if re.match(rf"^\s*{re.escape(key)}\s*=", line):
            out.append(f"{key}={value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    reset_settings_cache()


def _refresh_settings() -> None:
    """Re-read .env; rebuild the DB engine only if the database URL changed (safe inside a running server)."""
    from . import db as dbmod
    from .settings import get_settings, reset_settings_cache

    reset_settings_cache()
    engine = dbmod._engine
    if engine is not None and engine.url.render_as_string(hide_password=False) != get_settings().database_url:
        dbmod.reset_engine()


def _in_process_client():
    """Start the real app in this process and return a TestClient context manager."""
    from fastapi.testclient import TestClient

    _refresh_settings()
    from .main import create_app

    # Secure (HTTPS-only) cookies are never sent over plain http, so test over https when they are on.
    base = "https://testserver" if _settings().cookie_secure else "http://testserver"
    return TestClient(create_app(), base_url=base, raise_server_exceptions=False)


# ---------------------------------------------------------------------------------------------
# checks - each returns a list of Results and never raises
# ---------------------------------------------------------------------------------------------
def check_cmd() -> list[Result]:
    cat, out = "CMD & scripts", []
    missing = [s for s in SCRIPTS if not (ROOT_DIR / s).exists()]
    if _settings().is_production:
        out.append(ok("scripts_present", cat, "Startup scripts", "Not needed on a cloud host (the host starts it)."))
    elif missing:
        out.append(
            problem(
                "scripts_present",
                cat,
                "Startup scripts",
                ERROR,
                f"Missing: {', '.join(missing)}",
                "The one-click scripts are missing, so the app can't be started by double-clicking.",
                "Download the project again from GitHub (Code > Download ZIP) and extract it unchanged.",
            )
        )
    else:
        out.append(ok("scripts_present", cat, "Startup scripts", "All 5 .bat scripts are present."))
        bad = [s for s in SCRIPTS if b"\r\n" not in (ROOT_DIR / s).read_bytes()]
        if bad:

            def convert(files=bad):
                for s in files:
                    p = ROOT_DIR / s
                    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
                return f"Converted {', '.join(files)} to Windows line endings."

            out.append(
                problem(
                    "scripts_crlf",
                    cat,
                    "Script line endings",
                    WARNING,
                    f"{', '.join(bad)} use Unix line endings",
                    "Windows CMD can misread .bat files without Windows line endings.",
                    "Convert them to CRLF line endings.",
                    Fix("Convert to CRLF", convert),
                )
            )
        else:
            out.append(ok("scripts_crlf", cat, "Script line endings", "Scripts use Windows line endings."))

    # The bug reported by the user: train.py replaced with the package's internal module.
    train_py = ROOT_DIR / "train.py"
    content = train_py.read_text(encoding="utf-8", errors="replace") if train_py.exists() else ""
    if "from student_performance.train import main" in content and "from . import" not in content:
        out.append(ok("train_entry", cat, "train.py entry script", "train.py is the correct launcher."))
    else:

        def restore():
            if train_py.exists():
                backup = train_py.with_name(f"train.py.bak-{int(time.time())}")
                shutil.copy2(train_py, backup)
            train_py.write_text(CANONICAL_TRAIN_PY, encoding="utf-8")
            return "Restored train.py (old file kept as a .bak copy)."

        out.append(
            problem(
                "train_entry",
                cat,
                "train.py entry script",
                ERROR,
                "train.py is missing or contains the wrong code ('attempted relative import' error)",
                "The root train.py was overwritten with the package's internal training module, which can't be "
                "run directly. That causes: ImportError: attempted relative import with no known parent package.",
                "Restore the 11-line launcher (a backup of the current file is kept).",
                Fix("Restore train.py", restore),
            )
        )

    pkg_files = [
        "src/student_performance/train.py",
        "src/student_performance/config.py",
        "src/student_platform/main.py",
        "src/student_platform/static/index.html",
    ]
    missing_files = [f for f in pkg_files if not (ROOT_DIR / f).exists()]
    if missing_files:
        out.append(
            problem(
                "project_files",
                cat,
                "Project files",
                ERROR,
                f"Missing: {', '.join(missing_files)}",
                "Files were moved or deleted, so Python can't find the program's code.",
                "Download the project again and extract it without moving files.",
            )
        )
    else:
        out.append(ok("project_files", cat, "Project files", "Folder structure is intact."))

    try:
        proc = subprocess.run(
            [sys.executable, "-c", "import sys; print(sys.version_info[:2])"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=ROOT_DIR,
        )
        if proc.returncode == 0:
            out.append(ok("python_exec", cat, "Python execution", f"Python runs: {sys.executable}"))
        else:
            out.append(
                problem(
                    "python_exec",
                    cat,
                    "Python execution",
                    ERROR,
                    proc.stderr.strip()[:200],
                    "Python could not run a simple command.",
                    "Reinstall Python 3.10+ from python.org.",
                )
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        out.append(
            problem(
                "python_exec",
                cat,
                "Python execution",
                ERROR,
                str(exc),
                "Python could not be started.",
                "Reinstall Python 3.10+ from python.org.",
            )
        )

    if sys.version_info < (3, 10):  # noqa: UP036 - clear message for users on old Python
        out.append(
            problem(
                "python_version",
                cat,
                "Python version",
                ERROR,
                platform.python_version(),
                "This program needs Python 3.10 or newer.",
                "Install Python 3.12 from python.org.",
            )
        )
    else:
        out.append(ok("python_version", cat, "Python version", f"Python {platform.python_version()}"))

    in_venv = sys.prefix != sys.base_prefix
    venv_dir = ROOT_DIR / ".venv"
    if _settings().is_production:
        out.append(ok("venv", cat, "Virtual environment", "Production: Python environment managed by the host."))
    elif in_venv:
        out.append(ok("venv", cat, "Virtual environment", f"Using {sys.prefix}"))
    else:
        out.append(
            problem(
                "venv",
                cat,
                "Virtual environment",
                WARNING,
                "Not running inside the project's .venv",
                "Packages are installed into your global Python, where other projects can break them.",
                "Run setup.bat once; start.bat and health-check.bat then use .venv automatically."
                if not venv_dir.exists()
                else "Use start.bat / health-check.bat, which use .venv.",
            )
        )
    return out


def check_dependencies() -> list[Result]:
    cat, out = "Dependencies", []
    from packaging.requirements import Requirement

    missing, outdated = [], []
    for line in _requirements():
        try:
            req = Requirement(line)
        except Exception:
            continue
        try:
            version = md.version(req.name)
        except md.PackageNotFoundError:
            missing.append(req.name)
            continue
        if req.specifier and not req.specifier.contains(version, prereleases=True):
            outdated.append(f"{req.name} {version} (needs {req.specifier})")

    def pip_install():
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(ROOT_DIR / "requirements.txt")],
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip()[-500:])
        return "Installed packages from requirements.txt."

    fix = Fix("pip install -r requirements.txt (downloads packages)", pip_install, risky=True)
    if missing:
        out.append(
            problem(
                "packages_missing",
                cat,
                "Required packages",
                ERROR,
                "Missing: " + ", ".join(missing),
                "The program uses these libraries but they are not installed, so it can't start.",
                "Install them with setup.bat (or pip install -r requirements.txt).",
                fix,
            )
        )
    else:
        out.append(
            ok(
                "packages_missing",
                cat,
                "Required packages",
                f"All {len(_requirements())} required packages are installed.",
            )
        )
    if outdated:
        out.append(
            problem(
                "packages_versions",
                cat,
                "Package versions",
                WARNING,
                "; ".join(outdated),
                "Some installed versions are older than the project needs, which can cause odd errors.",
                "Upgrade them with pip install -r requirements.txt.",
                fix,
            )
        )
    else:
        out.append(ok("packages_versions", cat, "Package versions", "Installed versions satisfy requirements.txt."))
    return out


def check_configuration() -> list[Result]:
    cat, out = "Configuration", []
    from .cli import ensure_env_file
    from .settings import ENV_FILE

    s = _settings()
    if s.is_production and not ENV_FILE.exists():
        out.append(ok("env_file", cat, ".env file", "Production: settings come from the host's environment."))
    elif not (ROOT_DIR / ".env.example").exists():
        out.append(
            problem(
                "env_example",
                cat,
                ".env.example",
                WARNING,
                "Missing",
                "The documented example configuration is missing.",
                "Restore it from GitHub.",
            )
        )
    if not ENV_FILE.exists() and not s.is_production:
        out.append(
            problem(
                "env_file",
                cat,
                ".env file",
                ERROR,
                ".env does not exist",
                "The program's settings file (with its secret key) hasn't been created yet.",
                "Create .env from .env.example with a new random SECRET_KEY.",
                Fix("Create .env", lambda: ensure_env_file() and "Created .env." or ".env exists."),
            )
        )
        return out
    if ENV_FILE.exists():
        out.append(ok("env_file", cat, ".env file", f"Found {ENV_FILE.name}"))
    other = [p for p in s.problems if "SECRET_KEY" not in p]
    if other:
        for i, p in enumerate(other):
            out.append(
                problem(
                    f"config_{i}",
                    cat,
                    "Setting",
                    ERROR if s.is_production else WARNING,
                    p,
                    "A value in .env is invalid or unsafe for this environment.",
                    "Edit .env and correct the value (see .env.example for help).",
                )
            )
    else:
        out.append(ok("config_values", cat, "Settings", f"Environment '{s.env}', all values valid."))
    if s.is_production and not s.email_enabled:
        out.append(
            problem(
                "email",
                cat,
                "Email (password reset)",
                WARNING,
                "SMTP is not configured",
                "Students who forget their password won't receive a reset email.",
                "Set SMTP_HOST, SMTP_USER, SMTP_PASSWORD and SMTP_FROM in the host's environment.",
            )
        )
    elif not s.email_enabled:
        out.append(
            ok("email", cat, "Email (password reset)", "Development mode: reset emails are written to logs/outbox.log.")
        )
    else:
        out.append(ok("email", cat, "Email (password reset)", f"SMTP server {s.smtp_host} configured."))
    return out


def _add_env_to_gitignore() -> str:
    with open(ROOT_DIR / ".gitignore", "a", encoding="utf-8") as fh:
        fh.write("\n.env\n")
    return "Added .env to .gitignore."


def check_security(client) -> list[Result]:
    cat, out = "Security", []
    from .settings import ENV_FILE

    s = _settings()
    if any("SECRET_KEY" in p for p in s.problems):

        def new_secret():
            _set_env_value("SECRET_KEY", secrets.token_urlsafe(48))
            return "Generated a new random SECRET_KEY in .env (everyone must log in again)."

        out.append(
            problem(
                "secret_key",
                cat,
                "Secret key",
                ERROR if s.is_production else WARNING,
                "SECRET_KEY is missing, default or too short",
                "The secret protects login sessions and reset links. A weak one lets attackers forge them.",
                "Generate a long random SECRET_KEY.",
                Fix("Generate new SECRET_KEY", new_secret, risky=s.is_production) if ENV_FILE.exists() else None,
            )
        )
    else:
        out.append(ok("secret_key", cat, "Secret key", "Strong random SECRET_KEY."))

    if s.is_production and not s.cookie_secure:
        out.append(
            problem(
                "cookie_secure",
                cat,
                "Secure cookies",
                ERROR,
                "COOKIE_SECURE is off in production",
                "Login cookies could be sent over unencrypted HTTP and stolen.",
                "Remove COOKIE_SECURE=false from the production environment.",
            )
        )
    else:
        out.append(
            ok(
                "cookie_secure",
                cat,
                "Secure cookies",
                "HTTPS-only cookies" if s.cookie_secure else "Development: HTTP cookies (OK locally)",
            )
        )

    gitignore = (ROOT_DIR / ".gitignore").read_text(encoding="utf-8") if (ROOT_DIR / ".gitignore").exists() else ""
    if re.search(r"^\.env$", gitignore, re.M):
        out.append(ok("env_ignored", cat, ".env kept out of Git", ".gitignore excludes .env"))
    else:
        out.append(
            problem(
                "env_ignored",
                cat,
                ".env kept out of Git",
                ERROR,
                ".env is not in .gitignore",
                "Your secrets could be uploaded to GitHub.",
                "Add a line '.env' to .gitignore.",
                Fix("Add .env to .gitignore", _add_env_to_gitignore),
            )
        )

    if client is not None:
        try:
            r = client.get("/api/public-config")
            needed = {"content-security-policy", "x-frame-options", "x-content-type-options"}
            have = {h.lower() for h in r.headers}
            if needed <= have:
                out.append(ok("headers", cat, "Security headers", "CSP, X-Frame-Options and nosniff are sent."))
            else:
                out.append(
                    problem(
                        "headers",
                        cat,
                        "Security headers",
                        ERROR,
                        f"Missing {needed - have}",
                        "Browsers aren't told to block clickjacking/script injection.",
                        "Reinstall the project files (src/student_platform/main.py).",
                    )
                )
            r = client.post("/api/auth/login", json={"email": "x@example.com", "password": "x"})
            if r.status_code == 403:
                out.append(ok("csrf", cat, "CSRF protection", "Requests without the CSRF header are rejected."))
            else:
                out.append(
                    problem(
                        "csrf",
                        cat,
                        "CSRF protection",
                        ERROR,
                        f"Got HTTP {r.status_code}, expected 403",
                        "Other websites could submit forms on a logged-in student's behalf.",
                        "Reinstall the project files (src/student_platform/main.py).",
                    )
                )
        except Exception as exc:
            out.append(
                problem(
                    "headers",
                    cat,
                    "Security headers",
                    ERROR,
                    str(exc),
                    "The security self-test could not run.",
                    "See the Backend result above.",
                )
            )

    try:
        from sqlalchemy import select

        from .db import session_scope
        from .models import User

        with session_scope() as db:
            hashes = db.execute(select(User.password_hash)).scalars().all()
        weak = [h for h in hashes if not h.startswith("scrypt$")]
        if weak:
            out.append(
                problem(
                    "password_storage",
                    cat,
                    "Password storage",
                    ERROR,
                    f"{len(weak)} account(s) without a proper password hash",
                    "Some passwords are not stored with secure hashing.",
                    "Ask those users to reset their password; investigate how they were created.",
                )
            )
        else:
            out.append(
                ok(
                    "password_storage",
                    cat,
                    "Password storage",
                    f"All {len(hashes)} account passwords are scrypt-hashed (none stored in plain text).",
                )
            )
    except Exception as exc:
        out.append(
            problem(
                "password_storage",
                cat,
                "Password storage",
                WARNING,
                f"Could not check: {exc}",
                "The database could not be read for this check.",
                "See the Database results.",
            )
        )
    return out


def check_database() -> list[Result]:
    cat, out = "Database", []
    from sqlalchemy import inspect, text

    from . import db as dbmod
    from .db import Base, init_db

    _refresh_settings()
    s = _settings()
    label = "SQLite (local file)" if s.is_sqlite else "PostgreSQL"
    try:
        t0 = time.perf_counter()
        with dbmod.get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        ms = (time.perf_counter() - t0) * 1000
        out.append(ok("db_connect", cat, "Connection", f"Connected to {label} in {ms:.0f} ms."))
    except Exception as exc:
        out.append(
            problem(
                "db_connect",
                cat,
                "Connection",
                ERROR,
                f"{label}: {str(exc).splitlines()[0][:200]}",
                "The program can't reach its database, so nobody can log in or save data.",
                "Check DATABASE_URL in .env (or the host's settings) and that the database server is "
                "running. Leave DATABASE_URL empty to use the local SQLite file.",
            )
        )
        return out

    from . import models  # noqa: F401

    existing = set(inspect(dbmod.get_engine()).get_table_names())
    missing = sorted(set(Base.metadata.tables) - existing)
    if missing:
        out.append(
            problem(
                "db_tables",
                cat,
                "Tables",
                ERROR,
                f"Missing tables: {', '.join(missing)}",
                "The database is empty or incomplete, so features that store data will fail.",
                "Create the missing tables (existing data is not touched).",
                Fix("Create missing tables", lambda: (init_db(), "Created missing tables.")[1]),
            )
        )
    else:
        out.append(ok("db_tables", cat, "Tables", f"All {len(Base.metadata.tables)} tables exist."))
        try:
            with dbmod.get_engine().connect() as conn:
                trans = conn.begin()
                conn.execute(text("INSERT INTO app_settings (key, value) VALUES ('__doctor__', 'x')"))
                val = conn.execute(text("SELECT value FROM app_settings WHERE key='__doctor__'")).scalar()
                trans.rollback()
            if val == "x":
                out.append(ok("db_write", cat, "Read/write test", "Write and read-back succeeded (rolled back)."))
            else:
                raise RuntimeError("read-back mismatch")
        except Exception as exc:
            out.append(
                problem(
                    "db_write",
                    cat,
                    "Read/write test",
                    ERROR,
                    str(exc)[:200],
                    "The database is read-only or locked, so new data can't be saved.",
                    "Check folder permissions for instance/ or the database user's rights.",
                )
            )

    if s.is_sqlite:
        from .backup import list_backups

        backups = list_backups(s.backup_dir)
        newest_age = None
        if backups:
            newest = backups[0]["name"]
            ts = datetime.strptime(newest[7:22], "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
            newest_age = (datetime.now(UTC) - ts).days
        if newest_age is None or newest_age > 7:
            from .backup import create_backup

            out.append(
                problem(
                    "db_backup",
                    cat,
                    "Backups",
                    WARNING,
                    "No backup yet" if newest_age is None else f"Newest backup is {newest_age} days old",
                    "Without recent backups, a broken disk or mistake could lose all student accounts.",
                    "Create a backup now (stored in backups/).",
                    Fix("Create a database backup", lambda: f"Backup created: {create_backup().name}"),
                )
            )
        else:
            out.append(ok("db_backup", cat, "Backups", f"Newest backup is {newest_age} day(s) old."))
    else:
        out.append(ok("db_backup", cat, "Backups", "PostgreSQL: use your provider's automatic daily backups."))
    return out


def check_ml() -> list[Result]:
    cat, out = "Machine learning", []
    from student_performance import config
    from student_performance.predict import models_exist

    if config.DATA_PATH.exists():
        out.append(ok("ml_data", cat, "Dataset", f"{config.DATA_PATH.name} present."))
    else:
        from student_performance.data import load_raw_data

        out.append(
            problem(
                "ml_data",
                cat,
                "Dataset",
                ERROR,
                "data/student_performance.csv is missing",
                "The model has no data to learn from.",
                "Regenerate the bundled synthetic dataset (replace it with real data any time).",
                Fix("Regenerate dataset", lambda: f"Created dataset with {len(load_raw_data())} rows."),
            )
        )
    from student_performance.train import train

    def retrain():
        train(verbose=False)
        from . import ml_service

        ml_service._models = None
        return "Trained and saved both models."

    if not models_exist() or not config.METRICS_PATH.exists():
        out.append(
            problem(
                "ml_models",
                cat,
                "Trained models",
                ERROR,
                "Model files are missing",
                "Predictions can't be made until the models are trained.",
                "Train the models (about 15-30 seconds).",
                Fix("Train models", retrain),
            )
        )
        return out
    try:
        import warnings

        from sklearn.exceptions import InconsistentVersionWarning

        from student_performance.predict import load_models

        with warnings.catch_warnings():
            # a version-mismatch warning means the saved model is unreliable
            warnings.simplefilter("error", InconsistentVersionWarning)
            load_models()
        out.append(ok("ml_models", cat, "Trained models", "Models load correctly with the installed scikit-learn."))
    except Exception as exc:
        out.append(
            problem(
                "ml_models",
                cat,
                "Trained models",
                ERROR,
                str(exc).splitlines()[0][:200],
                "The saved models were made with a different library version and can't be trusted.",
                "Retrain the models with the installed versions.",
                Fix("Retrain models", retrain),
            )
        )
    return out


def check_port() -> list[Result]:
    cat = "Port"
    from .launcher import find_free_port, health, port_free, running_server

    s = _settings()
    state = running_server()
    if state:
        return [ok("port", cat, "Port availability", f"Port {state['port']} is used by Student Platform itself.")]
    if port_free(s.host, s.port):
        return [ok("port", cat, "Port availability", f"Port {s.port} is free.")]
    if health(f"http://127.0.0.1:{s.port}"):
        return [ok("port", cat, "Port availability", f"Port {s.port} is serving Student Platform.")]
    new_port = find_free_port(s.host, s.port + 1)

    def change_port():
        _set_env_value("PORT", str(new_port))
        _set_env_value("PUBLIC_BASE_URL", f"http://localhost:{new_port}")
        return f"PORT changed to {new_port} in .env."

    return [
        problem(
            "port",
            cat,
            "Port availability",
            ERROR,
            f"Port {s.port} is used by another program",
            "Two programs can't listen on the same port. start.bat picks a free one automatically, "
            "but the setting in .env should be changed permanently.",
            f"Use port {new_port} instead (or close the other program).",
            Fix(f"Set PORT={new_port} in .env", change_port, risky=True) if new_port else None,
        )
    ]


def check_backend_frontend_api_auth(client) -> list[Result]:
    out: list[Result] = []
    if client is None:
        return out
    # Backend
    r = client.get("/api/health")
    if r.status_code == 200 and r.json().get("status") == "ok":
        out.append(
            ok(
                "backend_inproc",
                "Backend",
                "Backend self-test",
                "The web server code starts and /api/health reports database and model OK.",
            )
        )
    else:
        out.append(
            problem(
                "backend_inproc",
                "Backend",
                "Backend self-test",
                ERROR,
                f"/api/health returned {r.status_code}: {r.text[:150]}",
                "The backend starts but a core part (database or model) is broken.",
                "Look at the Database and Machine learning results for the cause.",
            )
        )
    # Frontend
    files = ["index.html", "js/app.js", "js/charts.js", "css/app.css"]
    static = ROOT_DIR / "src" / "student_platform" / "static"
    missing = [f for f in files if not (static / f).exists() or (static / f).stat().st_size == 0]
    if missing:
        out.append(
            problem(
                "frontend_files",
                "Frontend",
                "Website files",
                ERROR,
                f"Missing: {', '.join(missing)}",
                "The website can't be shown without these files.",
                "Download the project again.",
            )
        )
    else:
        r1, r2, r3 = client.get("/"), client.get("/static/js/app.js"), client.get("/static/css/app.css")
        if r1.status_code == 200 and 'id="app"' in r1.text and r2.status_code == 200 and r3.status_code == 200:
            out.append(ok("frontend_files", "Frontend", "Website files", "Home page, scripts and styles are served."))
        else:
            out.append(
                problem(
                    "frontend_files",
                    "Frontend",
                    "Website files",
                    ERROR,
                    f"HTTP {r1.status_code}/{r2.status_code}/{r3.status_code}",
                    "The server can't deliver the website files.",
                    "Download the project again.",
                )
            )
    # API + authentication: full flow in a throwaway database so real data is never touched.
    from sqlalchemy.orm import sessionmaker

    from .db import Base, get_db, make_engine

    tmp = Path(tempfile.mkdtemp(prefix="doctor-"))
    engine = make_engine(f"sqlite:///{(tmp / 'doctor.db').as_posix()}")
    Base.metadata.create_all(engine)
    TmpSession = sessionmaker(bind=engine, expire_on_commit=False)

    def tmp_db():
        db = TmpSession()
        try:
            yield db
        finally:
            db.close()

    client.app.dependency_overrides[get_db] = tmp_db
    from .security import limiter

    def reset_limits():
        for key in (
            "register:testclient",
            "login-ip:testclient",
            "login-email:doctor-a@example.com",
            "login-email:doctor-b@example.com",
        ):
            limiter.reset(key)

    reset_limits()
    h = {"X-Requested-With": "XMLHttpRequest"}
    sample = {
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
    steps = []
    try:
        pw = "Doctor" + secrets.token_hex(4) + "9"
        a = {"email": "doctor-a@example.com", "full_name": "Doctor A", "password": pw}
        b = {"email": "doctor-b@example.com", "full_name": "Doctor B", "password": pw}
        steps.append(("register", client.post("/api/auth/register", json=a, headers=h).status_code == 201))
        steps.append(("session cookie", client.get("/api/me").status_code == 200))
        rp = client.post("/api/predictions", json=sample, headers=h)
        steps.append(("save prediction", rp.status_code == 201))
        pid = rp.json().get("prediction", {}).get("id") if rp.status_code == 201 else None
        steps.append(("logout", client.post("/api/auth/logout", headers=h).status_code == 204))
        steps.append(("logged out blocks access", client.get("/api/me").status_code == 401))
        steps.append(
            (
                "wrong password rejected",
                client.post("/api/auth/login", json={**a, "password": "Wrong123x"}, headers=h).status_code == 401,
            )
        )
        client.post("/api/auth/register", json=b, headers=h)
        steps.append(
            (
                "privacy: other student can't read it",
                pid is not None and client.get(f"/api/predictions/{pid}").status_code == 404,
            )
        )
        steps.append(("student blocked from admin", client.get("/api/admin/stats").status_code == 403))
        steps.append(
            (
                "login",
                client.post("/api/auth/login", json={"email": a["email"], "password": pw}, headers=h).status_code
                == 200,
            )
        )
        client.post("/api/auth/logout", headers=h)
    except Exception as exc:
        steps.append((f"exception: {exc}", False))
    finally:
        client.app.dependency_overrides.pop(get_db, None)
        client.cookies.clear()
        reset_limits()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [n for n, passed in steps if not passed]
    api_steps = {"save prediction", "privacy: other student can't read it", "student blocked from admin"}
    api_failed = [f for f in failed if f in api_steps or f.startswith("exception")]
    auth_failed = [f for f in failed if f not in api_steps]
    if api_failed:
        out.append(
            problem(
                "api_flow",
                "API",
                "API endpoints",
                ERROR,
                "Failed: " + ", ".join(api_failed),
                "Core API features don't behave correctly.",
                "Check logs/app.log for the error.",
            )
        )
    else:
        out.append(
            ok(
                "api_flow",
                "API",
                "API endpoints",
                "Predictions, privacy (404 for other students' data) and admin protection (403) verified.",
            )
        )
    if auth_failed:
        out.append(
            problem(
                "auth_flow",
                "Authentication",
                "Login system",
                ERROR,
                "Failed: " + ", ".join(auth_failed),
                "Students may be unable to register, log in or log out.",
                "Check logs/app.log; make sure SECRET_KEY is set and the database works.",
            )
        )
    else:
        out.append(
            ok(
                "auth_flow",
                "Authentication",
                "Login system",
                "Register, session, logout and login tested end to end (in a throwaway database).",
            )
        )
    return out


def check_auth_extras() -> list[Result]:
    cat, out = "Authentication", []
    from .security import hash_password, verify_password

    t0 = time.perf_counter()
    hsh = hash_password("Check1234")
    ms = (time.perf_counter() - t0) * 1000
    if verify_password("Check1234", hsh) and not verify_password("Check1235", hsh):
        out.append(ok("hashing", cat, "Password hashing", f"scrypt hashing verified ({ms:.0f} ms per hash)."))
    else:
        out.append(
            problem(
                "hashing",
                cat,
                "Password hashing",
                ERROR,
                "Verification self-test failed",
                "Passwords can't be checked correctly.",
                "Reinstall the project files.",
            )
        )
    try:
        from .db import session_scope
        from .models import PasswordResetToken, User, UserSession

        with session_scope() as db:
            admins = db.query(User).filter_by(role="admin", is_active=True).count()
            now = datetime.now(UTC)
            expired = db.query(UserSession).filter(UserSession.expires_at < now).count()
            expired += db.query(PasswordResetToken).filter(PasswordResetToken.expires_at < now).count()
        if admins:
            out.append(ok("admin_exists", cat, "Administrator account", f"{admins} active administrator(s)."))
        else:
            out.append(
                problem(
                    "admin_exists",
                    cat,
                    "Administrator account",
                    WARNING,
                    "No administrator account",
                    "Nobody can open the admin panel to manage students.",
                    "Create one: python -m student_platform.cli create-admin (setup.bat offers this).",
                )
            )
        if expired:

            def purge():
                with session_scope() as db:
                    n = db.query(UserSession).filter(UserSession.expires_at < datetime.now(UTC)).delete()
                    n += db.query(PasswordResetToken).filter(PasswordResetToken.expires_at < datetime.now(UTC)).delete()
                return f"Removed {n} expired sessions/reset links."

            out.append(
                problem(
                    "expired_sessions",
                    cat,
                    "Expired sessions",
                    WARNING,
                    f"{expired} expired sessions/reset links stored",
                    "Old login records pile up in the database.",
                    "Delete them (nobody is logged out).",
                    Fix("Delete expired sessions", purge),
                )
            )
        else:
            out.append(ok("expired_sessions", cat, "Expired sessions", "No expired sessions stored."))
    except Exception as exc:
        out.append(
            problem(
                "admin_exists",
                cat,
                "Administrator account",
                WARNING,
                f"Could not check: {exc}",
                "The database could not be read for this check.",
                "See the Database results.",
            )
        )
    return out


def check_live_server(live_url: str | None) -> list[Result]:
    cat = "Backend"
    from .launcher import health, running_server

    state = running_server()
    url = live_url or (state["url"] if state else None)
    if not url:
        return [
            problem(
                "backend_live",
                cat,
                "Running server",
                WARNING,
                "The server is not running right now",
                "Nothing is wrong with the code; the website is just switched off.",
                "Start it with start.bat (Windows) or ./start.sh.",
            )
        ]
    t0 = time.perf_counter()
    info = health(url, timeout=5)
    ms = (time.perf_counter() - t0) * 1000
    if info and info.get("status") == "ok":
        return [ok("backend_live", cat, "Running server", f"{url} answers in {ms:.0f} ms (database and model OK).")]
    return [
        problem(
            "backend_live",
            cat,
            "Running server",
            ERROR,
            f"{url} is not answering correctly ({info})",
            "The server process exists but isn't serving requests.",
            "Restart it with restart.bat; if it keeps failing, read logs/server.out.",
        )
    ]


def check_performance(client) -> list[Result]:
    cat, out = "Performance", []
    try:
        from . import ml_service

        t0 = time.perf_counter()
        ml_service.get_models()
        load_ms = (time.perf_counter() - t0) * 1000
        sample = {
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
        times = []
        for _ in range(10):
            t = time.perf_counter()
            ml_service.predict(sample)
            times.append((time.perf_counter() - t) * 1000)
        avg = sum(times) / len(times)
        status = HEALTHY if avg < 150 else WARNING if avg < 1000 else ERROR
        msg = f"Average prediction {avg:.0f} ms (model loaded in {load_ms:.0f} ms)."
        out.append(
            Result(
                "predict_speed",
                cat,
                "Prediction speed",
                status,
                msg,
                "" if status == HEALTHY else "Predictions are slow; students will wait.",
                "" if status == HEALTHY else "Use a faster machine or fewer model trees.",
            )
        )
    except Exception as exc:
        out.append(
            problem(
                "predict_speed",
                cat,
                "Prediction speed",
                ERROR,
                str(exc)[:200],
                "The prediction speed test failed.",
                "See the Machine learning results.",
            )
        )
    if client is not None:
        t = time.perf_counter()
        for _ in range(10):
            client.get("/api/public-config")
        api_ms = (time.perf_counter() - t) * 100
        status = HEALTHY if api_ms < 100 else WARNING
        out.append(
            Result(
                "api_speed",
                cat,
                "API response time",
                status,
                f"Average {api_ms:.0f} ms per request.",
                "" if status == HEALTHY else "API responses are slow (database may be overloaded).",
                "" if status == HEALTHY else "Check database latency and server load.",
            )
        )
    s = _settings()
    free_gb = shutil.disk_usage(ROOT_DIR).free / 1e9
    if free_gb < 1:
        out.append(
            problem(
                "disk",
                cat,
                "Disk space",
                WARNING,
                f"Only {free_gb:.1f} GB free",
                "Logs, backups and the database need space to grow.",
                "Free up disk space.",
            )
        )
    else:
        out.append(ok("disk", cat, "Disk space", f"{free_gb:.0f} GB free."))
    log_size = sum(p.stat().st_size for p in s.log_dir.glob("*") if p.is_file()) / 1e6 if s.log_dir.exists() else 0
    if log_size > 200:
        out.append(
            problem(
                "logs_size",
                cat,
                "Log size",
                WARNING,
                f"Logs use {log_size:.0f} MB",
                "Log files are large.",
                "Delete old files in the logs folder.",
            )
        )
    else:
        out.append(ok("logs_size", cat, "Log size", f"Logs use {log_size:.1f} MB."))
    return out


# ---------------------------------------------------------------------------------------------
# orchestration
# ---------------------------------------------------------------------------------------------
def _guard(fn, *args) -> list[Result]:
    try:
        return fn(*args)
    except Exception as exc:
        name = fn.__name__.replace("check_", "").replace("_", " ")
        return [
            problem(
                f"crash_{fn.__name__}",
                "Backend",
                f"Check '{name}'",
                ERROR,
                f"{type(exc).__name__}: {exc}",
                "The check itself crashed, which usually means a component is badly broken.",
                "Read the details: " + traceback.format_exc(limit=2).splitlines()[-1],
            )
        ]


def run_checks(live_url: str | None = None) -> list[Result]:
    results: list[Result] = []
    results += _guard(check_cmd)
    results += _guard(check_dependencies)
    from .launcher import REQUIRED_MODULES

    core_missing = []
    for mod in REQUIRED_MODULES:
        try:
            __import__(mod)
        except ImportError:
            core_missing.append(mod)
    if core_missing:
        return results  # the platform itself can't be imported; install packages first
    results += _guard(check_configuration)
    results += _guard(check_database)
    results += _guard(check_ml)
    results += _guard(check_port)
    client_cm = None
    try:
        client_cm = _in_process_client()
        client = client_cm.__enter__()
    except Exception as exc:
        client = None
        results.append(
            problem(
                "backend_inproc",
                "Backend",
                "Backend self-test",
                ERROR,
                f"The app failed to start: {type(exc).__name__}: {exc}",
                "The web server can't start, so the website is down.",
                "Fix the ERROR items above first (configuration, database, models), then re-run.",
            )
        )
    try:
        results += _guard(check_backend_frontend_api_auth, client)
        results += _guard(check_auth_extras)
        results += _guard(check_security, client)
        results += _guard(check_performance, client)
    finally:
        if client_cm is not None and client is not None:
            client_cm.__exit__(None, None, None)
    results += _guard(check_live_server, live_url)
    order = {c: i for i, c in enumerate(CATEGORIES)}
    return sorted(results, key=lambda r: order.get(r.category, 99))


def _confirm(question: str) -> bool:
    try:
        return input(f"  {question} [y/N]: ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def run_doctor(
    fix: bool = False,
    interactive: bool = True,
    assume_yes: bool = False,
    live_url: str | None = None,
    echo: Callable[[str], None] | None = None,
    max_rounds: int = 4,
) -> dict:
    started = time.perf_counter()
    echo = echo or (lambda _m: None)
    first = run_checks(live_url)
    results = first
    applied, skipped, failed, attempted = [], [], [], set()
    for round_no in range(1, max_rounds + 1):
        if not fix:
            break
        todo = [r for r in results if r.status in (ERROR, WARNING) and r.fix and r.id not in attempted]
        if not todo:
            break
        echo(f"\nRepair round {round_no}:")
        for r in todo:
            attempted.add(r.id)
            if r.fix.risky and not assume_yes:
                if not (interactive and _confirm(f"{r.name}: {r.fix.description}?")):
                    skipped.append({"id": r.id, "fix": r.fix.description, "reason": "needs your confirmation"})
                    echo(f"  - skipped (needs confirmation): {r.fix.description}")
                    continue
            try:
                note = r.fix.action()
                applied.append({"id": r.id, "fix": r.fix.description, "result": str(note)})
                echo(f"  - repaired: {note}")
            except Exception as exc:
                failed.append({"id": r.id, "fix": r.fix.description, "error": str(exc)[:300]})
                echo(f"  - repair failed: {r.fix.description}: {exc}")
        echo("  Re-checking ...")
        results = run_checks(live_url)  # never trust a repair without re-testing

    before = {r.id: r.status for r in first}
    fixed_ids = {a["id"] for a in applied}
    for r in results:
        if r.id in fixed_ids and before.get(r.id) in (ERROR, WARNING) and r.status == HEALTHY:
            r.status, r.message = FIXED, f"{r.message} (repaired and re-tested)"
    counts = {s: sum(1 for r in results if r.status == s) for s in (HEALTHY, FIXED, WARNING, ERROR)}
    overall = ERROR if counts[ERROR] else WARNING if counts[WARNING] else HEALTHY
    return {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "overall": overall,
        "summary": counts,
        "duration_seconds": round(time.perf_counter() - started, 1),
        "environment": _settings().env,
        "results": [r.to_dict() for r in results],
        "fixes_applied": applied,
        "fixes_skipped": skipped,
        "fixes_failed": failed,
    }


def save_report(report: dict, source: str = "cli", db=None) -> int | None:
    folder = ROOT_DIR / "reports" / "doctor"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        (folder / f"doctor-{stamp}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    except OSError:
        pass
    try:
        from .models import DoctorReport

        row = DoctorReport(
            source=source, overall=report["overall"], summary=report["summary"], results=report["results"]
        )
        if db is not None:
            db.add(row)
            db.flush()
            return row.id
        from .db import session_scope

        with session_scope() as s:
            s.add(row)
            s.flush()
            return row.id
    except Exception:
        return None


def _enable_windows_colors() -> bool:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return False
    if os.name == "nt":
        os.system("")  # turns on ANSI colour support in Windows 10+ consoles
    return True


def print_report(report: dict) -> None:
    color = _enable_windows_colors()
    tint = {HEALTHY: "\033[32m", FIXED: "\033[36m", WARNING: "\033[33m", ERROR: "\033[31m"}
    reset = "\033[0m"

    def tag(status: str) -> str:
        text_ = f"[{status}]".ljust(10)
        return f"{tint[status]}{text_}{reset}" if color else text_

    print("\n" + "=" * 72)
    print(" STUDENT SYSTEM DOCTOR - health report".ljust(50) + report["created_at"])
    print("=" * 72)
    current = None
    for r in report["results"]:
        if r["category"] != current:
            current = r["category"]
            print(f"\n{current}")
        print(f"  {tag(r['status'])} {r['name']}: {r['message']}")
        if r["status"] in (WARNING, ERROR):
            if r["explanation"]:
                print(f"             Why it matters: {r['explanation']}")
            if r["solution"]:
                print(f"             How to fix:     {r['solution']}")
            if r["auto_fix"]:
                kind = "asks first" if r["auto_fix"]["risky"] else "automatic"
                print(f"             Doctor can fix: {r['auto_fix']['description']} ({kind}; run with --fix)")
    s = report["summary"]
    print("\n" + "-" * 72)
    print(
        f" Overall: {tag(report['overall'])}  healthy {s['HEALTHY']}, fixed {s['FIXED']}, "
        f"warnings {s['WARNING']}, errors {s['ERROR']}  ({report['duration_seconds']} s)"
    )
    for item in report["fixes_skipped"]:
        print(f"  Not applied (needs confirmation): {item['fix']}")
    for item in report["fixes_failed"]:
        print(f"  Repair failed: {item['fix']} - {item['error']}")
    print("-" * 72)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m student_platform.doctor",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--fix", action="store_true", help="repair safe problems; ask before risky ones")
    parser.add_argument("--yes", action="store_true", help="with --fix: apply risky repairs without asking")
    parser.add_argument("--url", help="also check a running server at this URL")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    os.chdir(ROOT_DIR)
    if not args.json:
        print("Student System Doctor is examining the application ...")
    import logging

    from .logging_setup import configure_logging

    configure_logging()
    logging.getLogger("student_platform").setLevel(logging.ERROR)  # keep the report readable
    report = run_doctor(
        fix=args.fix,
        interactive=sys.stdin.isatty(),
        assume_yes=args.yes,
        live_url=args.url,
        echo=(lambda m: None) if args.json else print,
    )
    report["id"] = save_report(report)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
    return {HEALTHY: 0, WARNING: 0, ERROR: 2}[report["overall"]]


if __name__ == "__main__":
    raise SystemExit(main())
