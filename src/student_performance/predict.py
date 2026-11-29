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


def what_if(student: dict, regressor, changes: dict[str, float]) -> list[dict]:
    """Predicted score change for small improvements to individual habits."""
    base = float(np.clip(regressor.predict(coerce_features(pd.DataFrame([student])[config.FEATURES]))[0], 0, 100))
    rows = []
    for feature, delta in changes.items():
        lo, hi = config.NUMERIC_RANGES[feature]
        current = student.get(feature)
        if current is None or pd.isna(current):
            continue
        new_value = float(np.clip(current + delta, lo, hi))
        if new_value == current:
            continue
        modified = {**student, feature: new_value}
        new_score = float(
            np.clip(regressor.predict(coerce_features(pd.DataFrame([modified])[config.FEATURES]))[0], 0, 100)
        )
        rows.append(
            {
                "feature": feature,
                "from": current,
                "to": new_value,
                "score_change": round(new_score - base, 2),
            }
        )
    return sorted(rows, key=lambda r: r["score_change"], reverse=True)
