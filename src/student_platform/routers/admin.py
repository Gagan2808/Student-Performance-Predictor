"""Admin-only endpoints. Every route depends on ``require_admin``."""

from __future__ import annotations

import logging
import platform
import shutil
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, text
from sqlalchemy.orm import Session

from .. import app_settings, backup, ml_service
from ..db import get_db
from ..deps import audit, require_admin
from ..logging_setup import read_log_entries
from ..models import AuditLog, DoctorReport, Prediction, User, UserSession
from ..monitoring import metrics
from ..schemas import SettingsUpdate, UserAdminUpdate
from ..settings import get_settings

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])
log = logging.getLogger("student_platform.admin")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _user_row(user: User, prediction_count: int) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "school": user.school,
        "class_name": user.class_name,
        "created_at": user.created_at.isoformat(),
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "prediction_count": prediction_count,
    }


@router.get("/users")
def list_users(
    search: str = Query("", max_length=100),
    role: str = Query("", pattern="^(|student|admin)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    counts = db.query(Prediction.user_id, func.count(Prediction.id).label("n")).group_by(Prediction.user_id).subquery()
    query = db.query(User, func.coalesce(counts.c.n, 0)).outerjoin(counts, counts.c.user_id == User.id)
    if search:
        like = f"%{search.lower()}%"
        query = query.filter(or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like)))
    if role:
        query = query.filter(User.role == role)
    total = query.count()
    rows = query.order_by(User.created_at.desc(), User.id.desc()).offset((page - 1) * page_size).limit(page_size)
    return {"total": total, "page": page, "page_size": page_size, "items": [_user_row(u, n) for u, n in rows]}


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: UserAdminUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    if user.id == admin.id and not body.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't deactivate your own account.")
    user.is_active = body.is_active
    if not body.is_active:
        db.query(UserSession).filter_by(user_id=user.id).delete()  # sign them out immediately
    audit(db, "account_activated" if body.is_active else "account_deactivated", request, admin, f"user_id={user.id}")
    db.commit()
    count = db.query(Prediction).filter_by(user_id=user.id).count()
    return _user_row(user, count)


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    now = datetime.now(UTC)
    week = now - timedelta(days=7)
    students = db.query(User).filter_by(role="student")
    since = now - timedelta(days=29)
    signups = db.query(User.created_at).filter(User.role == "student", User.created_at >= since).all()
    by_day: dict[str, int] = {(since + timedelta(days=i)).date().isoformat(): 0 for i in range(30)}
    for (created,) in signups:
        key = created.date().isoformat()
        if key in by_day:
            by_day[key] += 1
    preds = db.query(Prediction)
    at_risk = preds.filter(Prediction.pass_probability < 0.5).count()
    total_preds = preds.count()
    return {
        "students_total": students.count(),
        "students_active": students.filter_by(is_active=True).count(),
        "students_new_7d": students.filter(User.created_at >= week).count(),
        "admins": db.query(User).filter_by(role="admin").count(),
        "predictions_total": total_preds,
        "predictions_7d": preds.filter(Prediction.created_at >= week).count(),
        "predictions_at_risk_share": round(at_risk / total_preds, 3) if total_preds else None,
        "active_sessions": db.query(UserSession).filter(UserSession.expires_at > now).count(),
        "signups_by_day": [{"date": d, "count": c} for d, c in by_day.items()],
    }


@router.get("/health")
def health(db: Session = Depends(get_db)):
    settings = get_settings()
    try:
        db.execute(text("SELECT 1"))
        database = "HEALTHY"
    except Exception as exc:  # pragma: no cover - reported to admin
        database = f"ERROR: {exc}"
    try:
        ml_service.get_models()
        model = "HEALTHY"
    except Exception as exc:  # pragma: no cover
        model = f"ERROR: {exc}"
    disk = shutil.disk_usage(settings.log_dir if settings.log_dir.exists() else ".")
    last = db.query(DoctorReport).order_by(DoctorReport.created_at.desc()).first()
    return {
        "backend": "HEALTHY",
        "database": database,
        "database_engine": "SQLite" if settings.is_sqlite else "PostgreSQL",
        "model": model,
        "environment": settings.env,
        "python": platform.python_version(),
        "email_configured": settings.email_enabled,
        "disk_free_gb": round(disk.free / 1e9, 1),
        "metrics": metrics.snapshot(),
        "last_doctor_report": (
            {"id": last.id, "created_at": last.created_at.isoformat(), "overall": last.overall} if last else None
        ),
    }


@router.get("/logs")
def logs(level: str = Query("WARNING", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$"), limit: int = 200):
    return {"items": read_log_entries(level, min(max(limit, 1), 500))}


@router.get("/audit")
def audit_log(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
    return {
        "items": [
            {
                "created_at": r.created_at.isoformat(),
                "event": r.event,
                "actor_id": r.actor_id,
                "detail": r.detail,
                "ip": r.ip,
            }
            for r in rows
        ]
    }


@router.get("/settings")
def get_platform_settings(db: Session = Depends(get_db)):
    return app_settings.get_all(db)


@router.put("/settings")
def update_platform_settings(
    body: SettingsUpdate, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    changes = body.model_dump(exclude_none=True)
    result = app_settings.update(db, changes)
    audit(db, "settings_changed", request, admin, ", ".join(sorted(changes)))
    db.commit()
    return result


@router.post("/doctor/run")
def run_doctor(
    request: Request,
    fix: bool = Query(False, description="Apply safe automatic repairs"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from ..doctor import run_doctor as _run
    from ..doctor import save_report

    report = _run(fix=fix, interactive=False, live_url=f"http://127.0.0.1:{get_settings().port}")
    saved = save_report(report, source="admin", db=db)
    audit(db, "doctor_run", request, admin, f"overall={report['overall']}")
    db.commit()
    return {**report, "id": saved}


@router.get("/doctor/reports")
def doctor_reports(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    rows = db.query(DoctorReport).order_by(DoctorReport.created_at.desc(), DoctorReport.id.desc()).limit(limit)
    return {
        "items": [
            {
                "id": r.id,
                "created_at": r.created_at.isoformat(),
                "source": r.source,
                "overall": r.overall,
                "summary": r.summary,
            }
            for r in rows
        ]
    }


@router.get("/doctor/reports/{report_id}")
def doctor_report(report_id: int, db: Session = Depends(get_db)):
    r = db.get(DoctorReport, report_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found.")
    return {
        "id": r.id,
        "created_at": r.created_at.isoformat(),
        "source": r.source,
        "overall": r.overall,
        "summary": r.summary,
        "results": r.results,
    }


@router.get("/backups")
def get_backups():
    return {"items": backup.list_backups()}


@router.post("/backups", status_code=status.HTTP_201_CREATED)
def create_backup(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        path = backup.create_backup()
    except Exception as exc:
        log.error("Backup failed: %s", exc)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Backup failed: {exc}") from exc
    audit(db, "backup_created", request, admin, path.name)
    db.commit()
    return {"name": path.name, "size_bytes": path.stat().st_size}


@router.get("/backups/{name}")
def download_backup(name: str):
    path = backup.backup_path(name)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Backup not found.")
    return FileResponse(path, filename=name, media_type="application/octet-stream")


@router.post("/batch-predict")
async def batch_predict(file: UploadFile = File(...)):
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File too large (max 5 MB).")
    try:
        csv_text, summary = ml_service.batch_predict_csv(content)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return Response(
        csv_text,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="predictions.csv"',
            "X-Rows": str(summary["rows"]),
            "X-Flagged-At-Risk": str(summary["flagged_at_risk"]),
            "X-Average-Score": str(summary["average_predicted_score"]),
        },
    )
