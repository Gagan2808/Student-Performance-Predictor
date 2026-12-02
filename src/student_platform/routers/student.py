"""Student endpoints: profile, account management, private predictions, insights.

Privacy rule: every query on predictions is filtered by the logged-in user's id.
Asking for someone else's record returns 404 (not 403) so ids can't be probed.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import app_settings, ml_service
from ..db import get_db
from ..deps import audit, cookie_name, current_session, require_user
from ..models import Prediction, User, UserSession
from ..schemas import (
    ChangePasswordIn,
    DeleteAccountIn,
    PredictionIn,
    PredictionOut,
    ProfileUpdate,
    StudentInputs,
    UserOut,
)
from ..security import hash_password, limiter, password_problems, verify_password

router = APIRouter(prefix="/api", tags=["student"])


@router.get("/me", response_model=UserOut)
def get_profile(user: User = Depends(require_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_profile(body: ProfileUpdate, user: User = Depends(require_user), db: Session = Depends(get_db)):
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(user, field, value)
    db.commit()
    return user


@router.post("/me/password")
def change_password(
    body: ChangePasswordIn,
    request: Request,
    user: User = Depends(require_user),
    sess: UserSession = Depends(current_session),
    db: Session = Depends(get_db),
):
    if not limiter.hit(f"pwchange:{user.id}", limit=10, window_seconds=3600):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later.")
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your current password is incorrect.")
    problems = password_problems(body.new_password, user.email, user.full_name)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(problems))
    user.password_hash = hash_password(body.new_password)
    # Sign out every other device, keep this one.
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.id != sess.id).delete()
    audit(db, "password_changed", request, user)
    db.commit()
    return {"message": "Password changed. Other devices have been signed out."}


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    body: DeleteAccountIn, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)
):
    if not app_settings.get(db, "allow_account_deletion"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account deletion is disabled. Contact your administrator.")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your password is incorrect.")
    if user.role == "admin" and db.query(User).filter_by(role="admin", is_active=True).count() <= 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You are the only administrator; create another admin first.")
    audit(db, "account_deleted", request, None, detail=f"user_id={user.id}")
    db.delete(user)  # cascades to sessions, predictions and reset tokens
    db.commit()
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(cookie_name(), path="/")
    return resp


# ---- Model / prediction ---------------------------------------------------------------
@router.get("/model/schema")
def model_schema(_: User = Depends(require_user)):
    return ml_service.schema()


@router.get("/model/insights")
def model_insights(_: User = Depends(require_user)):
    return ml_service.insights()


@router.get("/model/explore")
def model_explore(_: User = Depends(require_user)):
    return ml_service.explore()


@router.post("/predict")
def predict_preview(body: StudentInputs, _: User = Depends(require_user)):
    """Predict without saving (used for live what-if exploration)."""
    inputs = body.model_dump()
    return {**ml_service.predict(inputs), "what_if": ml_service.what_if_analysis(inputs)}


@router.post("/predictions", status_code=status.HTTP_201_CREATED)
def create_prediction(body: PredictionIn, user: User = Depends(require_user), db: Session = Depends(get_db)):
    if not limiter.hit(f"predict:{user.id}", limit=120, window_seconds=3600):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many predictions in a short time. Try later.")
    inputs = body.model_dump(exclude={"label"})
    result = ml_service.predict(inputs)
    record = Prediction(
        user_id=user.id,
        label=body.label,
        inputs=inputs,
        predicted_score=result["predicted_score"],
        predicted_grade=result["predicted_grade"],
        pass_probability=result["pass_probability"],
    )
    db.add(record)
    db.commit()
    return {
        "prediction": PredictionOut.model_validate(record).model_dump(mode="json"),
        **result,
        "what_if": ml_service.what_if_analysis(inputs),
    }


@router.get("/predictions")
def list_predictions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
):
    query = db.query(Prediction).filter(Prediction.user_id == user.id)
    total = query.count()
    rows = query.order_by(Prediction.created_at.desc(), Prediction.id.desc()).offset((page - 1) * page_size)
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [PredictionOut.model_validate(r).model_dump(mode="json") for r in rows.limit(page_size)],
    }


def _own_prediction(db: Session, user: User, prediction_id: int) -> Prediction:
    record = db.query(Prediction).filter_by(id=prediction_id, user_id=user.id).one_or_none()
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prediction not found.")
    return record


@router.get("/predictions/{prediction_id}", response_model=PredictionOut)
def get_prediction(prediction_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _own_prediction(db, user, prediction_id)


@router.delete("/predictions/{prediction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_prediction(prediction_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    db.delete(_own_prediction(db, user, prediction_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/dashboard")
def dashboard(user: User = Depends(require_user), db: Session = Depends(get_db)):
    base = db.query(Prediction).filter(Prediction.user_id == user.id)
    latest = base.order_by(Prediction.created_at.desc(), Prediction.id.desc()).first()
    stats = base.with_entities(
        func.count(Prediction.id), func.avg(Prediction.predicted_score), func.max(Prediction.predicted_score)
    ).one()
    trend = (
        base.order_by(Prediction.created_at.desc(), Prediction.id.desc())
        .limit(20)
        .with_entities(Prediction.created_at, Prediction.predicted_score, Prediction.pass_probability)
        .all()
    )
    return {
        "user": UserOut.model_validate(user).model_dump(mode="json"),
        "announcement": app_settings.get(db, "announcement"),
        "prediction_count": stats[0],
        "average_score": round(stats[1], 1) if stats[1] is not None else None,
        "best_score": stats[2],
        "latest": PredictionOut.model_validate(latest).model_dump(mode="json") if latest else None,
        "latest_risk": ml_service.risk_level(latest.pass_probability) if latest else None,
        "trend": [
            {"created_at": t.isoformat(), "predicted_score": s, "pass_probability": p} for t, s, p in reversed(trend)
        ],
    }
