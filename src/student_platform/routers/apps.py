"""App downloads, update checks and admin release management.

Public (no login needed - students download before they have an account):
    GET  /api/apps                                   latest published release per platform + availability
    GET  /api/apps/download/{id}                     the installer (or a redirect to where it is hosted)
    GET  /api/apps/latest?platform=android&current=  update check used by the Android app
    GET  /api/apps/update/windows/latest.yml         update feed used by the Windows app (electron-updater)
Admin:
    /api/admin/apps/releases ...                     upload, publish, withdraw, delete, statistics
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import app_settings, releases
from ..db import get_db
from ..deps import audit, require_admin
from ..models import AppRelease, DownloadEvent, Notification, User
from ..security import limiter

router = APIRouter(tags=["apps"])
log = logging.getLogger("student_platform.apps")


def _enabled(db: Session, platform: str) -> bool:
    return bool(app_settings.get(db, f"apps_{platform}_enabled"))


def release_dict(r: AppRelease, admin: bool = False) -> dict:
    d = {
        "id": r.id,
        "platform": r.platform,
        "version": r.version,
        "notes": r.notes,
        "size_bytes": r.size_bytes,
        "sha256": r.sha256,
        "min_os": r.min_os,
        "published_at": r.published_at.isoformat() if r.published_at else None,
        "download_url": f"/api/apps/download/{r.id}",
    }
    if admin:
        d.update(
            status=r.status,
            storage=r.storage,
            file_name=r.file_name,
            external_url=r.external_url,
            download_count=r.download_count,
            created_at=r.created_at.isoformat(),
        )
    return d


def latest_published(db: Session, platform: str) -> AppRelease | None:
    rows = db.query(AppRelease).filter_by(platform=platform, status="published").all()
    return max(rows, key=lambda r: releases.parse_version(r.version), default=None)


# ---- public -------------------------------------------------------------------------------
@router.get("/api/apps")
def apps_overview(db: Session = Depends(get_db)):
    s = app_settings.get_all(db)
    platforms = {}
    for p, meta in releases.PLATFORMS.items():
        latest = latest_published(db, p) if s[f"apps_{p}_enabled"] else None
        platforms[p] = {
            "label": meta["label"],
            "available": latest is not None,
            "latest": release_dict(latest) if latest else None,
        }
    return {"platforms": platforms, "pwa_enabled": s["apps_pwa_enabled"], "support_email": s["support_email"]}


def _serve(db: Session, release: AppRelease | None, request: Request):
    if release is None or release.status != "published" or not _enabled(db, release.platform):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This download is not available.")
    ip = request.client.host if request.client else ""
    counted = limiter.hit(f"download:{ip}:{release.id}", limit=5, window_seconds=3600)  # no inflated counts
    if counted:
        release.download_count += 1
        db.add(DownloadEvent(release_id=release.id, platform=release.platform))
        db.commit()
    if release.storage == "url":
        return RedirectResponse(release.external_url, status_code=status.HTTP_302_FOUND)
    path = releases.file_path(release.file_name)
    if path is None:
        log.error("Release file missing on disk: %s", release.file_name)
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "The installer file is missing on the server. Tell your administrator."
        )
    meta = releases.PLATFORMS[release.platform]
    return FileResponse(
        path, filename=release.file_name, media_type=meta["mime"] if path.suffix != ".zip" else "application/zip"
    )


@router.get("/api/apps/download/{release_id}")
def download(release_id: int, request: Request, db: Session = Depends(get_db)):
    return _serve(db, db.get(AppRelease, release_id), request)


@router.get("/api/apps/latest")
def latest(
    platform: str = Query(pattern="^(android|windows|macos)$"),
    current: str = Query("", max_length=20),
    db: Session = Depends(get_db),
):
    r = latest_published(db, platform) if _enabled(db, platform) else None
    return {
        "platform": platform,
        "current": current,
        "update_available": bool(r and current and releases.is_newer(r.version, current)),
        "latest": release_dict(r) if r else None,
    }


@router.get("/api/apps/update/windows/latest.yml")
def windows_update_feed(db: Session = Depends(get_db)):
    """electron-updater 'generic' feed. Only uploaded installers can be verified (their SHA-512 is known)."""
    r = latest_published(db, "windows") if _enabled(db, "windows") else None
    if r is None or r.storage != "file" or not r.sha512_b64:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Windows update available.")
    url = f"{r.id}/{r.file_name}"
    released = (r.published_at or r.created_at).isoformat()
    body = (
        f"version: {r.version}\nfiles:\n  - url: {url}\n    sha512: {r.sha512_b64}\n    size: {r.size_bytes}\n"
        f"path: {url}\nsha512: {r.sha512_b64}\nreleaseDate: '{released}'\n"
    )
    return Response(body, media_type="text/yaml", headers={"Cache-Control": "no-store"})


@router.get("/api/apps/update/windows/{release_id}/{file_name}")
def windows_update_file(release_id: int, file_name: str, request: Request, db: Session = Depends(get_db)):
    r = db.get(AppRelease, release_id)
    if r is None or r.platform != "windows" or r.file_name != file_name:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    return _serve(db, r, request)


# ---- admin --------------------------------------------------------------------------------
admin = APIRouter(prefix="/api/admin/apps", tags=["admin"], dependencies=[Depends(require_admin)])


@admin.get("/releases")
def list_releases(db: Session = Depends(get_db)):
    rows = db.query(AppRelease).all()
    rows.sort(key=lambda r: (r.platform, releases.parse_version(r.version)), reverse=True)
    return {"items": [release_dict(r, admin=True) for r in rows], "max_upload_mb": releases.MAX_UPLOAD_BYTES // 2**20}


@admin.post("/releases", status_code=status.HTTP_201_CREATED)
def create_release(
    request: Request,
    platform: str = Form(..., pattern="^(android|windows|macos)$"),
    version: str = Form(..., max_length=20),
    notes: str = Form("", max_length=2000),
    min_os: str = Form("", max_length=60),
    external_url: str = Form("", max_length=500),
    size_bytes: int = Form(0, ge=0),
    sha256: str = Form("", max_length=64),
    file: UploadFile | None = File(None),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        releases.parse_version(version)
    except releases.ReleaseError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    version = version.strip()
    if db.query(AppRelease).filter_by(platform=platform, version=version).first():
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{platform} {version} already exists. Use a higher version number."
        )
    has_file = file is not None and (file.filename or "") != ""
    if has_file == bool(external_url.strip()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Upload a file OR give a download link, not both.")
    release = AppRelease(
        platform=platform, version=version, notes=notes.strip(), min_os=min_os.strip(), created_by=user.id
    )
    if has_file:
        try:
            info = releases.store_upload(platform, version, file.file)
        except releases.ReleaseError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        release.storage = "file"
        for k, v in info.items():
            setattr(release, k, v)
    else:
        url = external_url.strip()
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.netloc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The download link must start with https://")
        if sha256 and not all(c in "0123456789abcdef" for c in sha256.lower()) or (sha256 and len(sha256) != 64):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "SHA-256 must be 64 hexadecimal characters.")
        release.storage, release.external_url, release.size_bytes, release.sha256 = (
            "url",
            url,
            size_bytes,
            sha256.lower(),
        )
    db.add(release)
    audit(db, "release_created", request, user, f"{platform} {version}")
    db.commit()
    return release_dict(release, admin=True)


def _get(db: Session, release_id: int) -> AppRelease:
    r = db.get(AppRelease, release_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Release not found.")
    return r


@admin.post("/releases/{release_id}/publish")
def publish(
    release_id: int,
    request: Request,
    notify: bool = Query(True),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    r = _get(db, release_id)
    if r.storage == "file" and releases.file_path(r.file_name) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The installer file is missing on the server; upload it again.")
    r.status, r.published_at = "published", datetime.now(UTC)
    if notify:
        label = releases.PLATFORMS[r.platform]["label"]
        db.add(
            Notification(
                kind="update",
                title=f"New {label} app: version {r.version}",
                body=(r.notes or "A new version of the Student Platform app is available.")[:500],
                link="#/download",
                created_by=user.id,
            )
        )
    audit(db, "release_published", request, user, f"{r.platform} {r.version}")
    db.commit()
    return release_dict(r, admin=True)


@admin.post("/releases/{release_id}/withdraw")
def withdraw(release_id: int, request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    r = _get(db, release_id)
    r.status = "withdrawn"
    audit(db, "release_withdrawn", request, user, f"{r.platform} {r.version}")
    db.commit()
    return release_dict(r, admin=True)


@admin.delete("/releases/{release_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_release(
    release_id: int, request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    r = _get(db, release_id)
    if r.status == "published":
        raise HTTPException(status.HTTP_409_CONFLICT, "Withdraw this release before deleting it.")
    if r.storage == "file":
        releases.delete_file(r.file_name)
    # Its "new version" message would now point at something that no longer exists.
    label = releases.PLATFORMS[r.platform]["label"]
    db.query(Notification).filter_by(kind="update", title=f"New {label} app: version {r.version}").delete()
    audit(db, "release_deleted", request, user, f"{r.platform} {r.version}")
    db.delete(r)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin.get("/stats")
def download_stats(db: Session = Depends(get_db)):
    since = datetime.now(UTC) - timedelta(days=29)
    by_platform = dict(
        db.query(AppRelease.platform, func.sum(AppRelease.download_count)).group_by(AppRelease.platform).all()
    )
    days = {(since + timedelta(days=i)).date().isoformat(): 0 for i in range(30)}
    for (created,) in db.query(DownloadEvent.created_at).filter(DownloadEvent.created_at >= since).all():
        key = created.date().isoformat()
        if key in days:
            days[key] += 1
    return {
        "total": int(sum(v or 0 for v in by_platform.values())),
        "by_platform": {p: int(by_platform.get(p) or 0) for p in releases.PLATFORMS},
        "by_day": [{"date": d, "count": c} for d, c in days.items()],
    }
