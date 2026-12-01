"""Export the trained models and model information into the Android app (on-phone mode).

Run from the project root after (re)training:   python apps/android/tools/export_model.py

Writes into apps/android/app/src/main/assets/model/:
  model.json     preprocessing + GradientBoosting trees + LogisticRegression (exact parameters)
  insights.json  same content as GET /api/model/insights
  explore.json   same content as GET /api/model/explore
  schema.json    same content as GET /api/model/schema (valid ranges and options)
and apps/android/app/src/test/resources/parity.json: Python's own predictions for 200 students, which the
Kotlin unit test compares against (the phone must give exactly the same answers as the server).
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from student_performance import config  # noqa: E402
from student_performance.data import clean_data, load_raw_data  # noqa: E402
from student_performance.predict import load_models, what_if  # noqa: E402
from student_performance.train import split_data  # noqa: E402
from student_platform import ml_service  # noqa: E402

ASSETS = ROOT / "apps/android/app/src/main/assets/model"
TEST_RES = ROOT / "apps/android/app/src/test/resources"


def preprocess(pipe) -> dict:
    ct = pipe.named_steps["preprocess"]
    num, cat = ct.named_transformers_["num"], ct.named_transformers_["cat"]
    return {
        "numeric": config.NUMERIC_FEATURES,
        "median": num.named_steps["imputer"].statistics_.tolist(),
        "mean": num.named_steps["scaler"].mean_.tolist(),
        "scale": num.named_steps["scaler"].scale_.tolist(),
        "categorical": config.CATEGORICAL_FEATURES,
        "categories": [[str(c) for c in cats] for cats in cat.named_steps["encoder"].categories_],
        "mode": [str(v) for v in cat.named_steps["imputer"].statistics_],
    }


def main() -> None:
    ml_service.ensure_models()
    reg, clf = load_models()
    gb, lr = reg.named_steps["model"], clf.named_steps["model"]
    trees = []
    for est in gb.estimators_[:, 0]:
        t = est.tree_
        trees.append(
            {
                "left": t.children_left.tolist(),
                "right": t.children_right.tolist(),
                "feature": t.feature.tolist(),
                "threshold": t.threshold.tolist(),
                "value": t.value[:, 0, 0].tolist(),
            }
        )
    model = {
        "trained_at": json.loads(config.METRICS_PATH.read_text())["trained_at"],
        "regressor": {
            "preprocess": preprocess(reg),
            "init": float(gb.init_.constant_.ravel()[0]),
            "learning_rate": gb.learning_rate,
            "trees": trees,
        },
        "classifier": {
            "preprocess": preprocess(clf),
            "coef": lr.coef_[0].tolist(),
            "intercept": float(lr.intercept_[0]),
        },
        "ranges": {f: list(r) for f, r in config.NUMERIC_RANGES.items()},
        "what_if_steps": config.WHAT_IF_STEPS,
        "grade_boundaries": config.GRADE_BOUNDARIES,
        "labels": config.FEATURE_LABELS,
    }
    ASSETS.mkdir(parents=True, exist_ok=True)
    TEST_RES.mkdir(parents=True, exist_ok=True)
    (ASSETS / "model.json").write_text(json.dumps(model, separators=(",", ":")))
    (ASSETS / "insights.json").write_text(json.dumps(ml_service.insights(), separators=(",", ":")))
    (ASSETS / "explore.json").write_text(json.dumps(ml_service.explore(), separators=(",", ":")))
    (ASSETS / "schema.json").write_text(json.dumps(ml_service.schema(), separators=(",", ":")))

    _, test = split_data(clean_data(load_raw_data()))
    rows = test[config.FEATURES].head(200)
    records = [{k: (None if v != v else v) for k, v in r.items()} for r in rows.astype(object).to_dict("records")]
    complete = [r for r in records if all(v is not None for v in r.values())][:20]
    (TEST_RES / "parity.json").write_text(
        json.dumps(
            {
                "rows": records,
                "raw_score": reg.predict(rows).tolist(),
                "pass_probability": clf.predict_proba(rows)[:, 1].tolist(),
                "what_if": [{"row": r, "result": what_if(r, reg)} for r in complete],
            }
        )
    )
    sizes = {p.name: p.stat().st_size // 1024 for p in ASSETS.iterdir()}
    print(f"Exported model trained {model['trained_at']} -> {ASSETS} {sizes} KB")


if __name__ == "__main__":
    main()
