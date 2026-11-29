"""Feature preprocessing as a reusable scikit-learn ``ColumnTransformer``.

Imputation, scaling and encoding live *inside* the model pipeline, so they are
fitted on the training split only (no data leakage) and applied identically when
the saved model predicts for new students.
"""

from __future__ import annotations

from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from . import config


def build_preprocessor() -> ColumnTransformer:
    numeric = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )
    categorical = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            (
                "encoder",
                OneHotEncoder(
                    categories=[config.CATEGORY_LEVELS[c] for c in config.CATEGORICAL_FEATURES],
                    handle_unknown="ignore",
                ),
            ),
        ]
    )
    return ColumnTransformer(
        transformers=[
            ("num", numeric, config.NUMERIC_FEATURES),
            ("cat", categorical, config.CATEGORICAL_FEATURES),
        ]
    )
