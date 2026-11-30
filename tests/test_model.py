import json

import numpy as np
import pandas as pd
import pytest

from student_performance import config
from student_performance.predict import predict_frame, predict_student, score_to_grade, what_if
from student_performance.preprocessing import build_preprocessor
from student_performance.train import split_data, train


def test_preprocessor_imputes_and_encodes(clean_df):
    X = clean_df[config.FEATURES]
    out = build_preprocessor().fit_transform(X)
    n_onehot = sum(len(config.CATEGORY_LEVELS[c]) for c in config.CATEGORICAL_FEATURES)
    assert out.shape == (len(X), len(config.NUMERIC_FEATURES) + n_onehot)
    assert not np.isnan(out).any()


def test_split_is_deterministic_and_stratified(clean_df):
    tr1, te1 = split_data(clean_df)
    tr2, te2 = split_data(clean_df)
    assert list(te1.index) == list(te2.index)
    assert len(te1) == pytest.approx(len(clean_df) * config.TEST_SIZE, abs=1)
    assert te1[config.PASS_TARGET].mean() == pytest.approx(clean_df[config.PASS_TARGET].mean(), abs=0.03)


def test_training_report_and_model_quality(trained):
    reg, clf = trained["regression"], trained["classification"]
    assert set(reg["cv"]) == {"Linear Regression", "Ridge Regression", "Random Forest", "Gradient Boosting"}
    assert reg["best_model"] == min(reg["cv"], key=lambda n: reg["cv"][n]["rmse_mean"])
    # The data has real signal, so the models must clearly beat a constant guess.
    assert reg["test"]["r2"] > 0.5
    assert clf["test"]["roc_auc"] > 0.75
    assert clf["test"]["balanced_accuracy"] > 0.6
    assert np.array(clf["test"]["confusion_matrix"]).sum() == trained["data"]["test_rows"]


def test_previous_score_is_among_top_features(trained):
    top = [r["feature"] for r in trained["feature_importance"][:3]]
    assert "previous_score" in top


def test_train_saves_artifacts(tmp_path, monkeypatch, raw_df):
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setattr(config, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(config, "REGRESSOR_PATH", tmp_path / "models" / "r.joblib")
    monkeypatch.setattr(config, "CLASSIFIER_PATH", tmp_path / "models" / "c.joblib")
    monkeypatch.setattr(config, "METRICS_PATH", tmp_path / "reports" / "m.json")
    train(df=raw_df.head(250), save=True, verbose=False)
    assert config.REGRESSOR_PATH.exists() and config.CLASSIFIER_PATH.exists()
    saved = json.loads(config.METRICS_PATH.read_text())
    assert "_models" not in saved and saved["regression"]["best_model"]


@pytest.mark.parametrize(
    "score,grade", [(95, "A"), (85, "A"), (84.9, "B"), (70, "B"), (65, "C"), (50, "D"), (49.9, "F"), (0, "F")]
)
def test_score_to_grade(score, grade):
    assert score_to_grade(score) == grade


def test_predict_student(trained, student):
    m = trained["_models"]
    out = predict_student(student, m["regressor"], m["classifier"])
    assert 0 <= out["predicted_score"] <= 100
    assert 0 <= out["pass_probability"] <= 1
    assert out["predicted_grade"] == score_to_grade(out["predicted_score"])
    assert out["predicted_pass"] in {"Pass", "Fail"}


def test_better_habits_predict_higher_scores(trained, student):
    m = trained["_models"]
    weak = {**student, "study_hours_per_week": 1, "attendance_pct": 45, "previous_score": 35, "motivation_level": "Low"}
    strong = {
        **student,
        "study_hours_per_week": 25,
        "attendance_pct": 98,
        "previous_score": 90,
        "motivation_level": "High",
    }
    w = predict_student(weak, m["regressor"], m["classifier"])
    s = predict_student(strong, m["regressor"], m["classifier"])
    assert s["predicted_score"] > w["predicted_score"] + 15
    assert s["pass_probability"] > w["pass_probability"]


def test_predict_frame_handles_missing_and_unknown_values(trained, student):
    m = trained["_models"]
    df = pd.DataFrame([student, {**student, "sleep_hours": None, "motivation_level": "Unknown"}])
    out = predict_frame(df, m["regressor"], m["classifier"])
    assert out["predicted_score"].notna().all()
    assert list(out.columns[: len(student)]) == list(student)


def test_predict_frame_rejects_missing_columns(trained, student):
    m = trained["_models"]
    with pytest.raises(ValueError, match="attendance_pct"):
        predict_frame(pd.DataFrame([student]).drop(columns=["attendance_pct"]), m["regressor"], m["classifier"])


def test_what_if_respects_ranges(trained, student):
    m = trained["_models"]
    rows = what_if(
        {**student, "attendance_pct": 100.0}, m["regressor"], {"attendance_pct": 10, "study_hours_per_week": 5}
    )
    features = [r["feature"] for r in rows]
    assert "attendance_pct" not in features  # already at the maximum
    assert features == ["study_hours_per_week"]
    assert rows[0]["to"] == 17.0
