"""Notifications: announcements and new-app-version messages for every student.

The website shows them in the bell menu and (with permission) as system notifications;
the Android app polls the unread count in the background and shows native notifications.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, require_admin, require_user
from ..models import Notification, NotificationRead, User
from ..security import as_utc

router = APIRouter(tags=["notifications"])


def _last_read(db: Session, user: User) -> datetime:
    row = db.get(NotificationRead, user.id)
    # New accounts start "caught up" from the moment they registered.
    return as_utc(row.last_read_at) if row else as_utc(user.created_at)


def _item(n: Notification, last_read: datetime) -> dict:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "link": n.link,
        "created_at": n.created_at.isoformat(),
        "unread": as_utc(n.created_at) > last_read,
    }


@router.get("/api/notifications")
def list_notifications(user: User = Depends(require_user), db: Session = Depends(get_db)):
    last = _last_read(db, user)
    rows = db.query(Notification).order_by(Notification.created_at.desc(), Notification.id.desc()).limit(30).all()
    items = [_item(n, last) for n in rows]
    return {"unread": sum(i["unread"] for i in items), "items": items}


@router.get("/api/notifications/unread-count")
def unread_count(user: User = Depends(require_user), db: Session = Depends(get_db)):
    last = _last_read(db, user)
    newest = db.query(Notification).order_by(Notification.created_at.desc(), Notification.id.desc()).first()
    count = db.query(Notification).filter(Notification.created_at > last).count()
    return {"unread": count, "latest": _item(newest, last) if newest and count else None}


@router.post("/api/notifications/read-all")
def mark_all_read(user: User = Depends(require_user), db: Session = Depends(get_db)):
    row = db.get(NotificationRead, user.id)
    now = datetime.now(UTC)
    if row:
        row.last_read_at = now
    else:
        db.add(NotificationRead(user_id=user.id, last_read_at=now))
    db.commit()
    return {"unread": 0}


class NotificationIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(default="", max_length=500)
    link: str = Field(default="", max_length=200)

    @field_validator("title", "body")
    @classmethod
    def _text(cls, v: str) -> str:
        v = " ".join(v.split())
        if "<" in v or ">" in v:
            raise ValueError("must not contain < or >")
        return v

    @field_validator("link")
    @classmethod
    def _link(cls, v: str) -> str:
        v = v.strip()
        if v and not v.startswith("#/"):
            raise ValueError("must be a page inside the platform, such as #/download")
        return v


@router.post("/api/admin/notifications", status_code=status.HTTP_201_CREATED)
def send_notification(
    body: NotificationIn, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    n = Notification(kind="announcement", title=body.title, body=body.body, link=body.link, created_by=admin.id)
    db.add(n)
    audit(db, "notification_sent", request, admin, body.title[:100])
    db.commit()
    return {"id": n.id}
