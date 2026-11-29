"""Model training: compare candidates with cross-validation, keep the best.

Run from the project root::

    python -m student_performance.train          # (with src/ on PYTHONPATH)
    python train.py                              # convenience wrapper
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import (
    GradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.linear_model import LinearRegression, LogisticRegression, Ridge
from sklearn.model_selection import KFold, StratifiedKFold, cross_validate, train_test_split
from sklearn.pipeline import Pipeline

from . import config
from .data import clean_data, data_quality_report, load_raw_data
from .evaluate import classification_metrics, permutation_feature_importance, regression_metrics
from .preprocessing import build_preprocessor


def regression_candidates() -> dict:
    return {
        "Linear Regression": LinearRegression(),
        "Ridge Regression": Ridge(alpha=1.0),
        "Random Forest": RandomForestRegressor(
            n_estimators=300, min_samples_leaf=3, random_state=config.RANDOM_STATE, n_jobs=-1
        ),
        "Gradient Boosting": GradientBoostingRegressor(
            n_estimators=300, learning_rate=0.05, max_depth=3, random_state=config.RANDOM_STATE
        ),
    }


def classification_candidates() -> dict:
    return {
        "Logistic Regression": LogisticRegression(max_iter=1000, class_weight="balanced"),
        "Random Forest": RandomForestClassifier(
            n_estimators=300,
            min_samples_leaf=3,
            class_weight="balanced",
            random_state=config.RANDOM_STATE,
            n_jobs=-1,
        ),
    }


def make_pipeline(estimator) -> Pipeline:
    return Pipeline(steps=[("preprocess", build_preprocessor()), ("model", estimator)])


def split_data(df: pd.DataFrame):
    """Deterministic, stratified (on pass/fail) train/test split."""
    return train_test_split(
        df,
        test_size=config.TEST_SIZE,
        random_state=config.RANDOM_STATE,
        stratify=df[config.PASS_TARGET],
    )


def _select_best(candidates: dict, X, y, cv, scoring: dict, rank_by: str, higher_is_better: bool):
    results = {}
    for name, estimator in candidates.items():
        scores = cross_validate(make_pipeline(clone(estimator)), X, y, cv=cv, scoring=scoring)
        results[name] = {}
        for metric in scoring:
            values = scores[f"test_{metric}"]
            if metric in ("rmse", "mae"):  # sklearn returns negated errors
                values = -values
            results[name][f"{metric}_mean"] = float(np.mean(values))
            results[name][f"{metric}_std"] = float(np.std(values))
    key = f"{rank_by}_mean"
    best = (max if higher_is_better else min)(results, key=lambda n: results[n][key])
    return best, results


def train(df: pd.DataFrame | None = None, save: bool = True, verbose: bool = True) -> dict:
    """Train both models end to end and return the metrics report."""
    raw = load_raw_data() if df is None else df
    quality = data_quality_report(raw)
    data = clean_data(raw)
    train_df, test_df = split_data(data)
    X_train, X_test = train_df[config.FEATURES], test_df[config.FEATURES]

    log = print if verbose else (lambda *a, **k: None)
    log(f"Rows: raw={len(raw)} clean={len(data)} train={len(train_df)} test={len(test_df)}")

    # ---- Regression: predict the final score --------------------------------
    y_train_r, y_test_r = train_df[config.TARGET], test_df[config.TARGET]
    best_reg_name, reg_cv = _select_best(
        regression_candidates(),
        X_train,
        y_train_r,
        cv=KFold(config.CV_FOLDS, shuffle=True, random_state=config.RANDOM_STATE),
        scoring={"rmse": "neg_root_mean_squared_error", "mae": "neg_mean_absolute_error", "r2": "r2"},
        rank_by="rmse",
        higher_is_better=False,
    )
    for name, r in reg_cv.items():
        log(f"  [reg] {name:<20} CV RMSE {r['rmse_mean']:.2f} ± {r['rmse_std']:.2f}  R² {r['r2_mean']:.3f}")
    regressor = make_pipeline(regression_candidates()[best_reg_name]).fit(X_train, y_train_r)
    reg_test = regression_metrics(y_test_r, regressor.predict(X_test))
    log(f"  -> best regressor: {best_reg_name}  test {reg_test}")

    # ---- Classification: predict pass / fail --------------------------------
    y_train_c, y_test_c = train_df[config.PASS_TARGET], test_df[config.PASS_TARGET]
    best_clf_name, clf_cv = _select_best(
        classification_candidates(),
        X_train,
        y_train_c,
        cv=StratifiedKFold(config.CV_FOLDS, shuffle=True, random_state=config.RANDOM_STATE),
        scoring={
            "balanced_accuracy": "balanced_accuracy",
            "f1": "f1",
            "accuracy": "accuracy",
            "roc_auc": "roc_auc",
        },
        # ~15% of students fail, so rank by balanced accuracy (both classes count equally)
        rank_by="balanced_accuracy",
        higher_is_better=True,
    )
    for name, r in clf_cv.items():
        log(
            f"  [clf] {name:<20} CV bal.acc {r['balanced_accuracy_mean']:.3f} "
            f"± {r['balanced_accuracy_std']:.3f}  AUC {r['roc_auc_mean']:.3f}"
        )
    classifier = make_pipeline(classification_candidates()[best_clf_name]).fit(X_train, y_train_c)
    clf_test = classification_metrics(y_test_c, classifier.predict(X_test), classifier.predict_proba(X_test)[:, 1])
    log(
        f"  -> best classifier: {best_clf_name}  test bal.acc {clf_test['balanced_accuracy']:.3f} "
        f"fail-recall {clf_test['fail_recall']:.3f}"
    )

    importance = permutation_feature_importance(regressor, X_test, y_test_r)

    report = {
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data": {
            **quality,
            "clean_rows": int(len(data)),
            "train_rows": int(len(train_df)),
            "test_rows": int(len(test_df)),
        },
        "regression": {"best_model": best_reg_name, "cv": reg_cv, "test": reg_test},
        "classification": {"best_model": best_clf_name, "cv": clf_cv, "test": clf_test},
        "feature_importance": importance,
    }

    if save:
        config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
        config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(regressor, config.REGRESSOR_PATH)
        joblib.dump(classifier, config.CLASSIFIER_PATH)
        config.METRICS_PATH.write_text(json.dumps(report, indent=2))
        log(f"Saved models to {config.MODELS_DIR} and metrics to {config.METRICS_PATH}")

    report["_models"] = {"regressor": regressor, "classifier": classifier}
    return report


def main() -> None:
    train()


if __name__ == "__main__":
    main()
