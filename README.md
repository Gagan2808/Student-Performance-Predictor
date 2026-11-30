# 🎓 Student Performance Predictor

Predicts a student's **final exam score** and their **risk of failing** from study habits,
attendance, previous results and background, and lets you explore the data, the models
and what-if scenarios in an interactive **Streamlit** dashboard.

Built with **Python · Pandas · Scikit-learn · Streamlit · Plotly**.

![Dashboard overview](docs/overview.png)

## Features

- **Data pipeline**: loading, schema validation, duplicate removal, range clipping and
  missing-value imputation.
- **Leak-free preprocessing**: imputation, scaling and one-hot encoding happen inside a
  Scikit-learn `Pipeline`, fitted on the training split only.
- **Model selection**: 4 regressors and 2 classifiers compared with 5-fold cross-validation;
  the best is chosen automatically.
- **Two predictions**: a final score (0–100) with a letter grade, and a pass/fail probability
  that is tuned to catch at-risk students.
- **Evaluation and explanation**: R², MAE, RMSE, balanced accuracy, ROC AUC, confusion matrix
  and permutation feature importance.
- **Interactive dashboard** with five tabs: overview, data exploration, model performance,
  single-student prediction with *what-if* analysis, and CSV batch prediction.
- **Tested**: 30 pytest tests, including a headless end-to-end test of the Streamlit app,
  plus GitHub Actions CI.

## Results (held-out test set, 200 students)

| Task | Selected model | Key metrics |
|---|---|---|
| Final score (regression) | Gradient Boosting | R² **0.71**, MAE **4.3 pts**, RMSE 5.2 pts, 68% within ±5 pts |
| Pass / fail (classification) | Logistic Regression (balanced) | Balanced accuracy **0.75**, ROC AUC **0.87**, catches **70%** of failing students |

Cross-validated comparison (5 folds, training set):

| Regressor | CV RMSE | CV R² |
|---|---|---|
| **Gradient Boosting** | **5.53** | **0.709** |
| Ridge Regression | 5.97 | 0.662 |
| Linear Regression | 5.97 | 0.662 |
| Random Forest | 6.32 | 0.621 |

The most important features are previous score, weekly study hours, sleep, attendance and
motivation. Full numbers are in [`reports/metrics.json`](reports/metrics.json).

> **Why balanced accuracy?** About 85% of students pass, so a model that always predicts
> "pass" would already be 85% accurate while being useless. The classifier uses balanced class
> weights and is selected by balanced accuracy, so it focuses on finding students who need help.

## Quick start

```bash
git clone https://github.com/Gagan2808/Student-Performance-Predictor.git
cd Student-Performance-Predictor
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

python train.py           # trains both models (~15 s) and writes reports/metrics.json
streamlit run app.py      # opens the dashboard at http://localhost:8501
pytest                    # runs the test suite
```

The dashboard also trains the models automatically on first launch if they are missing.
A `Makefile` provides shortcuts: `make train`, `make app`, `make test`, `make lint`.

![Prediction with what-if analysis](docs/predict.png)

## Project structure

```
├── app.py                         # Streamlit dashboard
├── train.py                       # `python train.py` entry point
├── data/student_performance.csv   # dataset (synthetic, 1,010 rows)
├── models/                        # trained pipelines (*.joblib, git-ignored)
├── reports/metrics.json           # evaluation report from the last training run
├── src/student_performance/
│   ├── config.py                  # paths, feature lists, constants
│   ├── data.py                    # generate / load / validate / clean data
│   ├── preprocessing.py           # ColumnTransformer (impute, scale, encode)
│   ├── train.py                   # CV model comparison, training, saving
│   ├── evaluate.py                # metrics and permutation importance
│   └── predict.py                 # inference, grading, what-if analysis
├── tests/                         # pytest suite (data, model, app)
└── .github/workflows/ci.yml       # lint, train and test on every push
```

## How it works

1. **Data**: `data.py` builds a reproducible synthetic dataset of 1,000 students (seed 42).
   The score depends on the features with realistic effects (diminishing returns on study
   time, an optimal sleep range, and so on) plus noise. About 3% missing values and 10
   duplicate rows are injected so that cleaning is exercised.
2. **Cleaning**: duplicates and rows without a target are dropped, numeric values are
   clipped to valid ranges, unknown categories become missing, and a `passed` label
   (score ≥ 50) is added.
3. **Split**: an 80/20 train/test split, stratified on pass/fail.
4. **Preprocessing**: numeric columns get median imputation and standard scaling;
   categorical columns get most-frequent imputation and one-hot encoding.
5. **Model selection**: each candidate pipeline is scored with 5-fold CV on the training
   set. The best is refit on the full training set and evaluated once on the test set.
6. **Explanation**: permutation importance measures how much test RMSE worsens when each
   feature is shuffled.
7. **Serving**: both pipelines are saved with `joblib` and loaded by the dashboard.

## Features used

| Feature | Type | Description |
|---|---|---|
| `study_hours_per_week` | numeric | 0–40 |
| `attendance_pct` | numeric | 0–100 |
| `previous_score` | numeric | previous exam score, 0–100 |
| `sleep_hours` | numeric | average per night |
| `assignments_completed_pct` | numeric | 0–100 |
| `tutoring_sessions_per_month` | numeric | 0–12 |
| `parental_education` | category | No Degree, High School, Bachelor's, Master's |
| `motivation_level` | category | Low, Medium, High |
| `internet_access` | category | Yes / No |
| `extracurricular` | category | Yes / No |

Target: `final_score` (0–100). Grades: A ≥ 85, B ≥ 70, C ≥ 60, D ≥ 50, F < 50.

## Using your own data

Replace `data/student_performance.csv` with a CSV that has the columns above plus
`final_score`, then run `python train.py` (or press **Retrain models** in the sidebar).
To score new students without labels, use the **Batch predict** tab.

## Limitations

The bundled data is **synthetic**, so the metrics show how the pipeline performs on data with
known structure; they do not describe real students. Predictions should support educators'
judgement and must not replace it.

## License

MIT. See [LICENSE](LICENSE).
