"""Inference helpers used by the dashboard (and usable from any script)."""

from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from . import config
from .data import coerce_features


def score_to_grade(score: float) -> str:
    for lower, grade in config.GRADE_BOUNDARIES:
        if score >= lower:
            return grade
    return "F"


def load_models(regressor_path: Path = config.REGRESSOR_PATH, classifier_path: Path = config.CLASSIFIER_PATH):
    return joblib.load(regressor_path), joblib.load(classifier_path)


def models_exist() -> bool:
    return config.REGRESSOR_PATH.exists() and config.CLASSIFIER_PATH.exists()


def predict_frame(df: pd.DataFrame, regressor, classifier) -> pd.DataFrame:
    """Add predicted score, grade, pass probability and pass label to ``df``."""
    missing = [c for c in config.FEATURES if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    X = coerce_features(df[config.FEATURES])
    out = df.copy()
    scores = np.clip(regressor.predict(X), 0, 100)
    out["predicted_score"] = scores.round(1)
    out["predicted_grade"] = [score_to_grade(s) for s in scores]
    out["pass_probability"] = classifier.predict_proba(X)[:, 1].round(3)
    out["predicted_pass"] = np.where(out["pass_probability"] >= 0.5, "Pass", "Fail")
    return out


def predict_student(student: dict, regressor, classifier) -> dict:
    row = predict_frame(pd.DataFrame([student]), regressor, classifier).iloc[0]
    return {
        "predicted_score": float(row["predicted_score"]),
        "predicted_grade": row["predicted_grade"],
        "pass_probability": float(row["pass_probability"]),
        "predicted_pass": row["predicted_pass"],
    }


def what_if(student: dict, regressor, changes: dict[str, float] | None = None) -> list[dict]:
    """Predicted score change when one habit changes at a time (all variants scored in one model call).

    ``changes`` maps a numeric feature to the step to try; by default ``config.WHAT_IF_STEPS`` (sleep moves
    towards the 7-8 hour optimum). Values are kept inside their valid ranges; unchanged ones are skipped.
    """
    if changes is None:
        changes = {**config.WHAT_IF_STEPS, "sleep_hours": 1.0 if float(student["sleep_hours"]) < 7.5 else -1.0}
    variants, applied = [student], []
    for feature, delta in changes.items():
        lo, hi = config.NUMERIC_RANGES[feature]
        current = student.get(feature)
        if current is None or pd.isna(current):
            continue
        new_value = float(np.clip(float(current) + delta, lo, hi))
        if new_value != float(current):
            variants.append({**student, feature: new_value})
            applied.append((feature, current, new_value))
    if not applied:
        return []
    scores = np.clip(regressor.predict(coerce_features(pd.DataFrame(variants)[config.FEATURES])), 0, 100)
    rows = [
        {"feature": f, "from": a, "to": b, "score_change": round(float(scores[i + 1] - scores[0]), 2)}
        for i, (f, a, b) in enumerate(applied)
    ]
    return sorted(rows, key=lambda r: r["score_change"], reverse=True)
