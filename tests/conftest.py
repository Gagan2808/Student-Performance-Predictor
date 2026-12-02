import pytest

from student_performance.data import clean_data, generate_dataset
from student_performance.train import train


@pytest.fixture(scope="session")
def raw_df():
    return generate_dataset(n_samples=400, seed=7)


@pytest.fixture(scope="session")
def clean_df(raw_df):
    return clean_data(raw_df)


@pytest.fixture(scope="session")
def trained(raw_df):
    """Train on a small dataset without writing any files."""
    return train(df=raw_df, save=False, verbose=False)


@pytest.fixture
def student():
    return {
        "study_hours_per_week": 12.0,
        "attendance_pct": 85.0,
        "previous_score": 65.0,
        "sleep_hours": 7.0,
        "assignments_completed_pct": 80.0,
        "tutoring_sessions_per_month": 1.0,
        "parental_education": "High School",
        "motivation_level": "Medium",
        "internet_access": "Yes",
        "extracurricular": "No",
    }


from platform_conftest import client  # noqa: E402,F401  (web-platform fixture)
