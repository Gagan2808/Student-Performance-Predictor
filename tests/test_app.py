"""Smoke test: run the whole Streamlit script headlessly and check it renders."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


@pytest.fixture(scope="module")
def app():
    at = AppTest.from_file(APP, default_timeout=300)
    at.run()
    return at


def test_app_runs_without_exceptions(app):
    assert not app.exception
    assert app.title[0].value.endswith("Student Performance Predictor")
    assert len(app.tabs) == 5


def test_app_shows_prediction(app):
    labels = [m.label for m in app.metric]
    assert "Predicted final score" in labels
    assert "Probability of passing" in labels


def test_changing_inputs_changes_prediction(app):
    def score(at):
        return next(m.value for m in at.metric if m.label == "Predicted final score")

    before = score(app)
    slider = {s.label: s for s in app.slider}
    slider["Study hours / week"].set_value(35.0)
    slider["Previous score"].set_value(95.0)
    next(b for b in app.button if b.label == "Predict").click()
    app.run()
    assert not app.exception
    assert score(app) != before
