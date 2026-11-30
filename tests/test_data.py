import numpy as np
import pandas as pd
import pytest

from student_performance import config
from student_performance.data import (
    clean_data,
    coerce_features,
    data_quality_report,
    generate_dataset,
    load_raw_data,
    validate_schema,
)


def test_generate_dataset_is_reproducible():
    a = generate_dataset(n_samples=200, seed=1)
    b = generate_dataset(n_samples=200, seed=1)
    pd.testing.assert_frame_equal(a, b)


def test_generated_data_has_expected_columns_and_issues(raw_df):
    validate_schema(raw_df)
    assert raw_df[config.TARGET].between(0, 100).all()
    assert raw_df[config.TARGET].notna().all()
    assert raw_df.duplicated().sum() > 0, "duplicates are injected on purpose"
    assert raw_df[config.FEATURES].isna().sum().sum() > 0, "missing values are injected on purpose"


def test_clean_data_removes_duplicates_and_adds_label(raw_df, clean_df):
    assert len(clean_df) == len(raw_df) - raw_df.duplicated().sum()
    assert not clean_df.duplicated().any()
    assert set(clean_df[config.PASS_TARGET].unique()) <= {0, 1}
    assert ((clean_df[config.TARGET] >= config.PASS_MARK) == clean_df[config.PASS_TARGET].astype(bool)).all()


def test_clean_data_drops_missing_target_and_clips_ranges(raw_df):
    dirty = raw_df.head(20).copy()
    dirty.loc[0, config.TARGET] = np.nan
    dirty.loc[1, "attendance_pct"] = 250
    dirty.loc[2, "study_hours_per_week"] = -3
    dirty.loc[3, "motivation_level"] = "Extreme"
    out = clean_data(dirty)
    assert out[config.TARGET].notna().all()
    assert out["attendance_pct"].max() <= 100
    assert out["study_hours_per_week"].min() >= 0
    assert "Extreme" not in set(out["motivation_level"].dropna())


def test_category_level_survives_csv_round_trip(tmp_path):
    """Regression test: a level literally named "None" was read back as NaN."""
    path = tmp_path / "data.csv"
    generate_dataset(n_samples=300, seed=3).to_csv(path, index=False)
    df = pd.read_csv(path)
    assert set(df["parental_education"].dropna()) <= set(config.CATEGORY_LEVELS["parental_education"])
    assert df["parental_education"].isna().mean() < 0.06


def test_load_raw_data_creates_file_when_missing(tmp_path):
    path = tmp_path / "nested" / "data.csv"
    df = load_raw_data(path)
    assert path.exists()
    assert len(df) > 0


def test_validate_schema_reports_missing_columns(clean_df):
    with pytest.raises(ValueError, match="previous_score"):
        validate_schema(clean_df.drop(columns=["previous_score"]))


def test_coerce_features_handles_bad_strings():
    df = pd.DataFrame({c: ["oops"] for c in config.FEATURES})
    out = coerce_features(df)
    assert out[config.FEATURES].isna().all().all()


def test_data_quality_report(raw_df):
    q = data_quality_report(raw_df)
    assert q["rows"] == len(raw_df)
    assert q["duplicate_rows"] == int(raw_df.duplicated().sum())
    assert config.TARGET not in q["missing_values"]
