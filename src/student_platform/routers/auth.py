"""Registration, login, logout and password reset."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from .. import app_settings
from ..db import get_db
from ..deps import audit, client_ip, cookie_name, current_session, require_user
from ..mailer import send_email
from ..models import PasswordResetToken, User, UserSession
from ..schemas import ForgotIn, LoginIn, RegisterIn, ResetIn, UserOut
from ..security import (
    as_utc,
    burn_password_check,
    hash_password,
    limiter,
    new_token,
    password_problems,
    token_digest,
    verify_password,
)
from ..settings import get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])
log = logging.getLogger("student_platform.auth")

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
RESET_TOKEN_MINUTES = 30
# Per-IP limits are generous because a whole school often shares one public IP address;
# per-account limits (10 logins / 15 min, lockout after 5 failures) stop password guessing.
PER_IP_REGISTER = 200  # per hour
PER_IP_LOGIN = 600  # per 15 minutes
PER_IP_FORGOT = 100  # per hour


def _too_many(message: str = "Too many attempts. Please wait a few minutes and try again."):
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, message)


def start_session(db: Session, user: User, request: Request, response: Response) -> None:
    settings = get_settings()
    token = new_token()
    db.add(
        UserSession(
            token_hash=token_digest(token),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(hours=settings.session_hours),
            ip=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:255],
        )
    )
    response.set_cookie(
        cookie_name(),
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not limiter.hit(f"register:{client_ip(request)}", limit=PER_IP_REGISTER, window_seconds=3600):
        raise _too_many()
    if not app_settings.get(db, "registration_open"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Registration is currently closed. Please contact your school.")
    email = body.email.lower()
    problems = password_problems(body.password, email, body.full_name)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(problems))
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists. Try logging in.")
    user = User(
        email=email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        school=body.school,
        class_name=body.class_name,
        role="student",
        last_login_at=datetime.now(UTC),
    )
    db.add(user)
    db.flush()
    start_session(db, user, request, response)
    audit(db, "register", request, user)
    db.commit()
    log.info("New student registered (id=%s)", user.id)
    return user


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    email = body.email.lower()
    if not limiter.hit(f"login-ip:{client_ip(request)}", limit=PER_IP_LOGIN, window_seconds=900):
        raise _too_many()
    if not limiter.hit(f"login-email:{email}", limit=10, window_seconds=900):
        raise _too_many()

    user = db.query(User).filter_by(email=email).first()
    now = datetime.now(UTC)
    if user is None:
        burn_password_check(body.password)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password.")
    if user.locked_until and as_utc(user.locked_until) > now:
        raise _too_many("Too many failed attempts. This account is locked for a few minutes.")
    if not verify_password(body.password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_logins = 0
            audit(db, "account_locked", request, user)
            log.warning("Account locked after repeated failed logins (id=%s)", user.id)
        audit(db, "login_failed", request, user)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password.")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account has been deactivated. Contact your administrator.")

    user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
    start_session(db, user, request, response)
    audit(db, "login", request, user)
    db.commit()
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response, sess: UserSession | None = Depends(current_session), db: Session = Depends(get_db)):
    if sess is not None:
        db.delete(sess)
        db.commit()
    response.delete_cookie(cookie_name(), path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(require_user)):
    return user


GENERIC_RESET_MESSAGE = "If an account exists for that email, a reset link has been sent. It is valid for 30 minutes."


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    email = body.email.lower()
    if not limiter.hit(f"forgot-ip:{client_ip(request)}", limit=PER_IP_FORGOT, window_seconds=3600) or not limiter.hit(
        f"forgot-email:{email}", limit=3, window_seconds=3600
    ):
        raise _too_many()
    user = db.query(User).filter_by(email=email, is_active=True).first()
    if user is not None:
        token = new_token()
        db.add(
            PasswordResetToken(
                token_hash=token_digest(token),
                user_id=user.id,
                expires_at=datetime.now(UTC) + timedelta(minutes=RESET_TOKEN_MINUTES),
            )
        )
        audit(db, "password_reset_requested", request, user)
        db.commit()
        link = f"{get_settings().public_base_url}/#/reset?token={token}"
        send_email(
            user.email,
            "Reset your Student Platform password",
            f"Hello {user.full_name},\n\nUse this link to choose a new password (valid for "
            f"{RESET_TOKEN_MINUTES} minutes):\n\n{link}\n\nIf you did not ask for this, you can ignore this email.",
        )
    # Same answer whether or not the account exists, so emails can't be discovered here.
    return {"message": GENERIC_RESET_MESSAGE}


@router.post("/reset-password")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    if not limiter.hit(f"reset-ip:{client_ip(request)}", limit=20, window_seconds=3600):
        raise _too_many()
    record = db.query(PasswordResetToken).filter_by(token_hash=token_digest(body.token)).one_or_none()
    now = datetime.now(UTC)
    if record is None or record.used_at is not None or as_utc(record.expires_at) <= now:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This reset link is invalid or has expired. Request a new one."
        )
    user = record.user
    problems = password_problems(body.password, user.email, user.full_name)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(problems))
    user.password_hash = hash_password(body.password)
    user.failed_logins, user.locked_until = 0, None
    record.used_at = now
    db.query(UserSession).filter_by(user_id=user.id).delete()  # log out everywhere
    audit(db, "password_reset", request, user)
    db.commit()
    return {"message": "Your password has been changed. You can now log in."}
