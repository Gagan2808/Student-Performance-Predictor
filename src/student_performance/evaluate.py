"""Evaluation metrics and model explanation helpers."""

from __future__ import annotations

import numpy as np
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
    root_mean_squared_error,
)

from . import config


def regression_metrics(y_true, y_pred) -> dict:
    return {
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "rmse": float(root_mean_squared_error(y_true, y_pred)),
        "r2": float(r2_score(y_true, y_pred)),
        "within_5_points_pct": float(np.mean(np.abs(np.asarray(y_true) - np.asarray(y_pred)) <= 5) * 100),
    }


def classification_metrics(y_true, y_pred, y_proba) -> dict:
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, y_pred)),
        # share of students who actually failed that the model flags as at risk
        "fail_recall": float(recall_score(y_true, y_pred, pos_label=0, zero_division=0)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "roc_auc": float(roc_auc_score(y_true, y_proba)),
        # rows = actual [fail, pass], columns = predicted [fail, pass]
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
    }


def permutation_feature_importance(model, X, y, n_repeats: int = 10) -> list[dict]:
    """How much the test RMSE worsens when each *original* feature is shuffled.

    Works on raw columns (before one-hot encoding), so results are readable.
    """
    result = permutation_importance(
        model,
        X,
        y,
        n_repeats=n_repeats,
        random_state=config.RANDOM_STATE,
        scoring="neg_root_mean_squared_error",
    )
    rows = [
        {"feature": f, "importance": float(m), "std": float(s)}
        for f, m, s in zip(X.columns, result.importances_mean, result.importances_std, strict=True)
    ]
    return sorted(rows, key=lambda r: r["importance"], reverse=True)
