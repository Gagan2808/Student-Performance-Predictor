"""Bridge between the web platform and the existing ML package (student_performance)."""

from __future__ import annotations

import io
import json
import logging
import threading

import pandas as pd

from student_performance import config
from student_performance.data import clean_data, load_raw_data
from student_performance.predict import load_models, models_exist, predict_frame
from student_performance.train import train

log = logging.getLogger("student_platform.ml")
_lock = threading.Lock()
_models: tuple | None = None

WHAT_IF_STEPS = {
    "study_hours_per_week": 5.0,
    "attendance_pct": 10.0,
    "assignments_completed_pct": 10.0,
    "tutoring_sessions_per_month": 2.0,
}


def ensure_models(allow_training: bool = True) -> None:
    if models_exist() and config.METRICS_PATH.exists():
        return
    if not allow_training:
        raise RuntimeError("Trained models are missing. Run: python train.py")
    log.warning("Trained models not found - training now (takes ~15 s)")
    train(verbose=False)


def get_models():
    global _models
    if _models is None:
        with _lock:
            if _models is None:
                ensure_models()
                _models = load_models()
    return _models


def reload_models() -> None:
    global _models
    with _lock:
        _models = None
    get_models()


def predict(inputs: dict) -> dict:
    regressor, classifier = get_models()
    row = predict_frame(pd.DataFrame([inputs]), regressor, classifier).iloc[0]
    return {
        "predicted_score": float(row["predicted_score"]),
        "predicted_grade": str(row["predicted_grade"]),
        "pass_probability": float(row["pass_probability"]),
        "predicted_pass": str(row["predicted_pass"]),
        "risk_level": risk_level(float(row["pass_probability"])),
    }


def risk_level(pass_probability: float) -> str:
    if pass_probability < 0.5:
        return "at_risk"
    if pass_probability < 0.75:
        return "borderline"
    return "on_track"


def what_if_analysis(inputs: dict) -> list[dict]:
    """Score change for one habit change at a time. All variants are scored in a single model call."""
    from student_performance.data import coerce_features

    regressor, _ = get_models()
    steps = {**WHAT_IF_STEPS, "sleep_hours": 1.0 if inputs["sleep_hours"] < 7.5 else -1.0}
    variants, changes = [inputs], []
    for feature, delta in steps.items():
        lo, hi = config.NUMERIC_RANGES[feature]
        current = float(inputs[feature])
        new_value = min(max(current + delta, lo), hi)
        if new_value != current:
            variants.append({**inputs, feature: new_value})
            changes.append((feature, current, new_value))
    scores = regressor.predict(coerce_features(pd.DataFrame(variants)[config.FEATURES])).clip(0, 100)
    rows = [
        {
            "feature": f,
            "label": config.FEATURE_LABELS[f],
            "from": a,
            "to": b,
            "score_change": round(float(scores[i + 1] - scores[0]), 2),
        }
        for i, (f, a, b) in enumerate(changes)
    ]
    return sorted(rows, key=lambda r: r["score_change"], reverse=True)


def insights() -> dict:
    """Model quality and dataset summary (aggregate only, no individual records)."""
    get_models()
    metrics = json.loads(config.METRICS_PATH.read_text())
    df = clean_data(load_raw_data())
    grades = pd.cut(df[config.TARGET], bins=[-1, 50, 60, 70, 85, 101], labels=list("FDCBA"), right=False)
    return {
        "trained_at": metrics["trained_at"],
        "dataset": {
            "students": int(len(df)),
            "average_score": round(float(df[config.TARGET].mean()), 1),
            "pass_rate": round(float(df[config.PASS_TARGET].mean()), 3),
            "grade_counts": {g: int(grades.value_counts().get(g, 0)) for g in "ABCDF"},
            "synthetic": True,
        },
        "regression": metrics["regression"],
        "classification": metrics["classification"],
        "feature_importance": [
            {**f, "label": config.FEATURE_LABELS[f["feature"]]} for f in metrics["feature_importance"]
        ],
        "pass_mark": config.PASS_MARK,
        "grade_boundaries": config.GRADE_BOUNDARIES,
    }


def schema() -> dict:
    return {
        "numeric": {
            f: {"min": lo, "max": hi, "label": config.FEATURE_LABELS[f]}
            for f, (lo, hi) in config.NUMERIC_RANGES.items()
        },
        "categorical": {
            f: {"options": opts, "label": config.FEATURE_LABELS[f]} for f, opts in config.CATEGORY_LEVELS.items()
        },
    }


def batch_predict_csv(content: bytes) -> tuple[str, dict]:
    """Score an uploaded CSV. Returns (csv_text, summary). Raises ValueError for bad input."""
    try:
        df = pd.read_csv(io.BytesIO(content))
    except Exception as exc:  # pandas raises many types for malformed files
        raise ValueError(f"Could not read the CSV file: {exc}") from exc
    if df.empty:
        raise ValueError("The CSV file has no rows.")
    if len(df) > 20_000:
        raise ValueError("At most 20,000 rows per file.")
    regressor, classifier = get_models()
    out = predict_frame(df, regressor, classifier)
    summary = {
        "rows": int(len(out)),
        "average_predicted_score": round(float(out["predicted_score"].mean()), 1),
        "flagged_at_risk": int((out["predicted_pass"] == "Fail").sum()),
    }
    return out.to_csv(index=False), summary
