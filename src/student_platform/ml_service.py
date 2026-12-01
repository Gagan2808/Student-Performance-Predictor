"""Bridge between the web platform and the existing ML package (student_performance)."""

from __future__ import annotations

import io
import json
import logging
import threading
from functools import lru_cache

import numpy as np
import pandas as pd

from student_performance import config
from student_performance.data import clean_data, load_raw_data
from student_performance.predict import load_models, models_exist, predict_frame, score_to_grade, what_if
from student_performance.train import train

log = logging.getLogger("student_platform.ml")
_lock = threading.Lock()
_models: tuple | None = None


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
    explore.cache_clear()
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
    regressor, _ = get_models()
    return [{**r, "label": config.FEATURE_LABELS[r["feature"]]} for r in what_if(inputs, regressor)]


def insights() -> dict:
    """Model quality and dataset summary (aggregate only, no individual records)."""
    get_models()
    metrics = json.loads(config.METRICS_PATH.read_text())
    df = clean_data(load_raw_data())
    grades = df[config.TARGET].map(score_to_grade)
    return {
        "trained_at": metrics["trained_at"],
        "dataset": {
            "students": int(len(df)),
            "average_score": round(float(df[config.TARGET].mean()), 1),
            "pass_rate": round(float(df[config.PASS_TARGET].mean()), 3),
            "grade_counts": {g: int((grades == g).sum()) for _, g in config.GRADE_BOUNDARIES},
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


@lru_cache(maxsize=1)
def explore() -> dict:
    """Aggregate view of the training data (no individual records): distributions, each factor's
    relationship with the final score, correlations, prediction errors and data quality.
    (Brings the analysis from the former Streamlit dashboard into the platform.)"""
    from student_performance.data import data_quality_report
    from student_performance.train import split_data

    raw = load_raw_data()
    df = clean_data(raw)
    regressor, _ = get_models()

    def hist(values, edges):
        counts = np.histogram(values, bins=edges)[0]
        return [{"label": f"{edges[i]:g}", "count": int(c)} for i, c in enumerate(counts)]

    features = {}
    for f in config.NUMERIC_FEATURES:
        groups = pd.qcut(df[f], q=5, duplicates="drop")
        agg = df.groupby(groups, observed=True).agg(
            n=(config.TARGET, "size"), avg=(config.TARGET, "mean"), pass_rate=(config.PASS_TARGET, "mean")
        )
        features[f] = [
            {
                "label": f"{iv.left:.1f}–{iv.right:.1f}",
                "n": int(r.n),
                "avg_score": round(float(r.avg), 1),
                "pass_rate": round(float(r.pass_rate), 3),
            }
            for iv, r in agg.iterrows()
        ]
    for f in config.CATEGORICAL_FEATURES:
        agg = df.groupby(f).agg(
            n=(config.TARGET, "size"), avg=(config.TARGET, "mean"), pass_rate=(config.PASS_TARGET, "mean")
        )
        features[f] = [
            {
                "label": lvl,
                "n": int(agg.loc[lvl, "n"]),
                "avg_score": round(float(agg.loc[lvl, "avg"]), 1),
                "pass_rate": round(float(agg.loc[lvl, "pass_rate"]), 3),
            }
            for lvl in config.CATEGORY_LEVELS[f]
            if lvl in agg.index
        ]
    corr = df[config.NUMERIC_FEATURES + [config.TARGET]].corr()[config.TARGET].drop(config.TARGET)
    _, test = split_data(df)
    residuals = test[config.TARGET].to_numpy() - regressor.predict(test[config.FEATURES])
    quality = data_quality_report(raw)
    return {
        "features": features,
        "labels": {f: config.FEATURE_LABELS[f] for f in config.FEATURES},
        "score_histogram": hist(df[config.TARGET], list(range(20, 101, 5))),
        "correlations": sorted(
            [{"feature": f, "label": config.FEATURE_LABELS[f], "r": round(float(v), 3)} for f, v in corr.items()],
            key=lambda c: -abs(c["r"]),
        ),
        "residual_histogram": hist(residuals, list(range(-16, 17, 2))),
        "within_5_points_pct": round(float(np.mean(np.abs(residuals) <= 5) * 100), 1),
        "quality": {
            **quality,
            "clean_rows": int(len(df)),
            "missing_labels": {config.FEATURE_LABELS.get(k, k): v for k, v in quality["missing_values"].items()},
        },
        "pass_mark": config.PASS_MARK,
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
