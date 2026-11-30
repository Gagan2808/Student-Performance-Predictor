"""Management commands.

python -m student_platform.cli init            create .env, database tables, trained model
python -m student_platform.cli create-admin    create (or promote) an administrator
python -m student_platform.cli ensure-admin    offer to create an admin if none exists (used by setup)
python -m student_platform.cli backup          back up the database
python -m student_platform.cli cleanup         delete expired sessions and reset links
"""

from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from datetime import UTC, datetime

from . import settings as settings_mod
from .settings import ROOT_DIR, reset_settings_cache


def ensure_env_file() -> bool:
    """Create .env from .env.example with a fresh random SECRET_KEY. Returns True if created."""
    env_file = settings_mod.ENV_FILE  # looked up at call time (tests point it elsewhere)
    if env_file.exists():
        return False
    example = ROOT_DIR / ".env.example"
    template = example.read_text(encoding="utf-8") if example.exists() else "APP_ENV=development\nSECRET_KEY=\n"
    lines = []
    for line in template.splitlines():
        if line.startswith("SECRET_KEY="):
            line = f"SECRET_KEY={secrets.token_urlsafe(48)}"
        lines.append(line)
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    reset_settings_cache()
    return True


def cmd_init(_args) -> int:
    if ensure_env_file():
        print("Created .env with a new random SECRET_KEY.")
    else:
        print(".env already exists - left unchanged.")
    from . import ml_service
    from .db import init_db

    init_db()
    print("Database tables are ready.")
    ml_service.ensure_models()
    print("Prediction model is ready.")
    return 0


def _prompt_password(email: str, name: str) -> str:
    from .security import password_problems

    while True:
        pw = getpass.getpass("Password (input hidden): ")
        problems = password_problems(pw, email, name)
        if problems:
            print("  " + " ".join(problems))
            continue
        if getpass.getpass("Repeat password: ") != pw:
            print("  Passwords do not match.")
            continue
        return pw


def create_admin(email: str, name: str, password: str | None = None) -> str:
    from .db import init_db, session_scope
    from .models import User
    from .security import hash_password

    init_db()
    email = email.strip().lower()
    with session_scope() as db:
        user = db.query(User).filter_by(email=email).first()
        if user:
            user.role, user.is_active = "admin", True
            return f"Existing account {email} is now an administrator."
        password = password or _prompt_password(email, name)
        db.add(User(email=email, full_name=name, password_hash=hash_password(password), role="admin"))
        return f"Administrator {email} created."


def cmd_create_admin(args) -> int:
    from email_validator import EmailNotValidError, validate_email

    email = args.email or input("Admin email: ").strip()
    name = args.name or input("Admin full name: ").strip() or "Administrator"
    try:
        email = validate_email(email, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        print(f"Invalid email address: {exc}")
        return 1
    print(create_admin(email, name))
    return 0


def cmd_ensure_admin(_args) -> int:
    from .db import init_db, session_scope
    from .models import User

    init_db()
    with session_scope() as db:
        if db.query(User).filter_by(role="admin").count():
            print("An administrator account already exists.")
            return 0
    if not sys.stdin.isatty():
        print("No administrator yet. Create one later with: python -m student_platform.cli create-admin")
        return 0
    answer = input("No administrator account exists yet. Create one now? [Y/n]: ").strip().lower()
    if answer in ("", "y", "yes"):
        return cmd_create_admin(argparse.Namespace(email=None, name=None))
    print("Skipped. Create one later with: python -m student_platform.cli create-admin")
    return 0


def cmd_backup(_args) -> int:
    from .backup import create_backup

    path = create_backup()
    print(f"Backup written to {path}")
    return 0


def cmd_cleanup(_args) -> int:
    from .db import init_db, session_scope
    from .models import PasswordResetToken, UserSession

    init_db()
    now = datetime.now(UTC)
    with session_scope() as db:
        s = db.query(UserSession).filter(UserSession.expires_at < now).delete()
        t = db.query(PasswordResetToken).filter(PasswordResetToken.expires_at < now).delete()
    print(f"Removed {s} expired sessions and {t} expired reset links.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m student_platform.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init").set_defaults(func=cmd_init)
    p = sub.add_parser("create-admin")
    p.add_argument("--email")
    p.add_argument("--name")
    p.set_defaults(func=cmd_create_admin)
    sub.add_parser("ensure-admin").set_defaults(func=cmd_ensure_admin)
    sub.add_parser("backup").set_defaults(func=cmd_backup)
    sub.add_parser("cleanup").set_defaults(func=cmd_cleanup)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
