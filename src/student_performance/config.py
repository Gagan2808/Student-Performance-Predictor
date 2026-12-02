"""Central configuration: paths, feature lists and modelling constants.

Keeping these in one place means the training pipeline, the dashboard and the
tests always agree on which columns exist and what they mean.
"""

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT_DIR / "data" / "student_performance.csv"
MODELS_DIR = ROOT_DIR / "models"
REPORTS_DIR = ROOT_DIR / "reports"

REGRESSOR_PATH = MODELS_DIR / "score_regressor.joblib"
CLASSIFIER_PATH = MODELS_DIR / "pass_classifier.joblib"
METRICS_PATH = REPORTS_DIR / "metrics.json"

RANDOM_STATE = 42
TEST_SIZE = 0.2
CV_FOLDS = 5

TARGET = "final_score"
PASS_TARGET = "passed"
PASS_MARK = 50.0

NUMERIC_FEATURES = [
    "study_hours_per_week",
    "attendance_pct",
    "previous_score",
    "sleep_hours",
    "assignments_completed_pct",
    "tutoring_sessions_per_month",
]

CATEGORICAL_FEATURES = [
    "parental_education",
    "motivation_level",
    "internet_access",
    "extracurricular",
]

FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES

# Allowed values / valid ranges, used for validation, cleaning and the UI.
CATEGORY_LEVELS = {
    "parental_education": ["No Degree", "High School", "Bachelor's", "Master's"],
    "motivation_level": ["Low", "Medium", "High"],
    "internet_access": ["No", "Yes"],
    "extracurricular": ["No", "Yes"],
}

NUMERIC_RANGES = {
    "study_hours_per_week": (0.0, 40.0),
    "attendance_pct": (0.0, 100.0),
    "previous_score": (0.0, 100.0),
    "sleep_hours": (3.0, 12.0),
    "assignments_completed_pct": (0.0, 100.0),
    "tutoring_sessions_per_month": (0.0, 12.0),
}

FEATURE_LABELS = {
    "study_hours_per_week": "Study hours / week",
    "attendance_pct": "Attendance (%)",
    "previous_score": "Previous score",
    "sleep_hours": "Sleep hours / night",
    "assignments_completed_pct": "Assignments completed (%)",
    "tutoring_sessions_per_month": "Tutoring sessions / month",
    "parental_education": "Parental education",
    "motivation_level": "Motivation level",
    "internet_access": "Internet access",
    "extracurricular": "Extracurricular activities",
    "final_score": "Final score",
}

# What-if analysis: how far each habit is moved (sleep is moved towards its 7-8 hour optimum).
WHAT_IF_STEPS = {
    "study_hours_per_week": 5.0,
    "attendance_pct": 10.0,
    "assignments_completed_pct": 10.0,
    "tutoring_sessions_per_month": 2.0,
}

# Letter-grade boundaries (lower bound inclusive), highest first.
GRADE_BOUNDARIES = [(85, "A"), (70, "B"), (60, "C"), (50, "D"), (0, "F")]
