"""Request dependencies: current user, role checks, audit helper."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, User, UserSession
from .security import as_utc, token_digest
from .settings import get_settings


def cookie_name() -> str:
    # "__Host-" cookies are locked to this exact host over HTTPS (production).
    return "__Host-spp_session" if get_settings().cookie_secure else "spp_session"


def client_ip(request: Request) -> str:
    return (request.client.host if request.client else "")[:64]


def current_session(request: Request, db: Session = Depends(get_db)) -> UserSession | None:
    token = request.cookies.get(cookie_name())
    if not token:
        return None
    sess = db.query(UserSession).filter_by(token_hash=token_digest(token)).one_or_none()
    if sess is None:
        return None
    if as_utc(sess.expires_at) <= datetime.now(UTC) or not sess.user.is_active:
        db.delete(sess)
        db.commit()
        return None
    return sess


def require_user(sess: UserSession | None = Depends(current_session)) -> User:
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please log in to continue.")
    return sess.user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required.")
    return user


def audit(db: Session, event: str, request: Request | None = None, actor: User | None = None, detail: str = ""):
    db.add(
        AuditLog(
            event=event,
            actor_id=actor.id if actor else None,
            detail=detail[:255],
            ip=client_ip(request) if request else "",
        )
    )
