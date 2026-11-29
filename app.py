"""Streamlit dashboard for the Student Performance Predictor.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from student_performance import config
from student_performance.data import clean_data, data_quality_report, load_raw_data
from student_performance.predict import (
    load_models,
    models_exist,
    predict_frame,
    predict_student,
    score_to_grade,
    what_if,
)
from student_performance.train import split_data, train

# Validated, colour-blind-safe palette (categorical slots 1-2, sequential blue,
# blue<->red diverging with a neutral midpoint).
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#8a8a8a"
SEQ_BLUES = ["#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#0f4a96"]
DIVERGING = [[0.0, "#ec4647"], [0.5, "#efefef"], [1.0, "#257de0"]]
LABELS = config.FEATURE_LABELS

st.set_page_config(page_title="Student Performance Predictor", page_icon="🎓", layout="wide")


# --------------------------------------------------------------------------- #
# Cached loaders
# --------------------------------------------------------------------------- #
@st.cache_data(show_spinner=False)
def get_data():
    raw = load_raw_data()
    return raw, clean_data(raw)


@st.cache_resource(show_spinner="Training models for the first time…")
def get_models():
    if not models_exist() or not config.METRICS_PATH.exists():
        train(verbose=False)
    regressor, classifier = load_models()
    metrics = json.loads(config.METRICS_PATH.read_text())
    return regressor, classifier, metrics


def style(fig: go.Figure, height: int = 360) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=80, b=10),
        title=dict(y=0.98, yanchor="top", yref="container"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""),
        hoverlabel=dict(font_size=13),
    )
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridwidth=1)
    return fig


raw_df, df = get_data()
regressor, classifier, metrics = get_models()
_, test_df = split_data(df)

# --------------------------------------------------------------------------- #
# Header
# --------------------------------------------------------------------------- #
st.title("🎓 Student Performance Predictor")
st.caption(
    "Predicts a student's final score and their risk of failing from study habits, "
    "attendance, prior results and background. Built with Pandas, Scikit-learn and Streamlit."
)

with st.sidebar:
    st.header("Model")
    st.markdown(
        f"**Score model:** {metrics['regression']['best_model']}  \n"
        f"**Pass/fail model:** {metrics['classification']['best_model']}  \n"
        f"**Trained:** {metrics['trained_at'][:16].replace('T', ' ')} UTC"
    )
    st.markdown(f"**Pass mark:** {config.PASS_MARK:.0f} / 100")
    if st.button("Retrain models", width="stretch"):
        with st.spinner("Retraining…"):
            train(verbose=False)
        get_models.clear()
        st.rerun()
    st.divider()
    st.caption(
        "Data is synthetic (generated with realistic relationships) — replace "
        "`data/student_performance.csv` with real data using the same columns."
    )

tab_overview, tab_explore, tab_model, tab_predict, tab_batch = st.tabs(
    ["📊 Overview", "🔍 Explore", "🧠 Model performance", "🎯 Predict", "📁 Batch predict"]
)

# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #
with tab_overview:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Students", f"{len(df):,}")
    c2.metric("Average final score", f"{df[config.TARGET].mean():.1f}")
    c3.metric("Pass rate", f"{df[config.PASS_TARGET].mean():.0%}")
    c4.metric("Model accuracy (R²)", f"{metrics['regression']['test']['r2']:.2f}")

    left, right = st.columns(2)
    with left:
        fig = px.histogram(
            df,
            x=config.TARGET,
            nbins=30,
            color_discrete_sequence=[BLUE],
            labels={config.TARGET: LABELS[config.TARGET]},
            title="Distribution of final scores",
        )
        fig.add_vline(
            x=config.PASS_MARK,
            line_dash="dash",
            line_color=GRAY,
            annotation_text="Pass mark",
            annotation_position="top right",
        )
        fig.update_traces(marker_line_width=1, marker_line_color="white")
        fig.update_layout(yaxis_title="Students", bargap=0.05)
        st.plotly_chart(style(fig), width="stretch")
    with right:
        grade_order = [g for _, g in config.GRADE_BOUNDARIES]
        grades = df[config.TARGET].map(score_to_grade)
        counts = grades.value_counts().reindex(grade_order, fill_value=0).reset_index()
        counts.columns = ["Grade", "Students"]
        fig = px.bar(
            counts, x="Grade", y="Students", title="Students by grade", color_discrete_sequence=[BLUE], text="Students"
        )
        fig.update_traces(textposition="outside", cliponaxis=False)
        st.plotly_chart(style(fig), width="stretch")

    st.subheader("Data quality")
    q = data_quality_report(raw_df)
    qc1, qc2 = st.columns([1, 2])
    qc1.markdown(
        f"- Raw rows: **{q['rows']:,}**\n"
        f"- Duplicate rows removed: **{q['duplicate_rows']}**\n"
        f"- Clean rows: **{len(df):,}**\n"
        f"- Missing values are imputed inside the model pipeline (median / most frequent)."
    )
    missing = pd.DataFrame(
        {
            "Column": [LABELS.get(k, k) for k in q["missing_values"]],
            "Missing values": list(q["missing_values"].values()),
        }
    )
    qc2.dataframe(missing, hide_index=True, width="stretch")

    with st.expander("Preview the dataset"):
        st.dataframe(df.head(50), width="stretch")

# --------------------------------------------------------------------------- #
# Explore
# --------------------------------------------------------------------------- #
with tab_explore:
    feature = st.selectbox(
        "Feature to compare with the final score",
        config.FEATURES,
        format_func=lambda c: LABELS[c],
    )
    left, right = st.columns(2)
    with left:
        if feature in config.NUMERIC_FEATURES:
            fig = px.scatter(
                df,
                x=feature,
                y=config.TARGET,
                opacity=0.55,
                color=df[config.PASS_TARGET].map({1: "Pass", 0: "Fail"}),
                color_discrete_map={"Pass": BLUE, "Fail": ORANGE},
                labels={feature: LABELS[feature], config.TARGET: LABELS[config.TARGET], "color": "Outcome"},
                title=f"{LABELS[feature]} vs final score",
                trendline=None,
            )
            fig.update_traces(marker=dict(size=8, line=dict(width=1, color="white")))
        else:
            order = config.CATEGORY_LEVELS[feature]
            fig = px.box(
                df.dropna(subset=[feature]),
                x=feature,
                y=config.TARGET,
                category_orders={feature: order},
                color_discrete_sequence=[BLUE],
                labels={feature: LABELS[feature], config.TARGET: LABELS[config.TARGET]},
                title=f"Final score by {LABELS[feature].lower()}",
            )
        st.plotly_chart(style(fig, 420), width="stretch")
    with right:
        if feature in config.NUMERIC_FEATURES:
            binned = pd.qcut(df[feature], q=5, duplicates="drop")
            rate = df.groupby(binned, observed=True)[config.PASS_TARGET].mean().reset_index()
            rate[feature] = [f"{iv.left:.1f}–{iv.right:.1f}" for iv in rate[feature]]
        else:
            rate = df.groupby(feature)[config.PASS_TARGET].mean().reindex(config.CATEGORY_LEVELS[feature]).reset_index()
        rate.columns = ["Group", "Pass rate"]
        fig = px.bar(
            rate,
            x="Group",
            y="Pass rate",
            title=f"Pass rate by {LABELS[feature].lower()}",
            color_discrete_sequence=[BLUE],
            text=rate["Pass rate"].map("{:.0%}".format),
        )
        fig.update_traces(textposition="outside", cliponaxis=False)
        fig.update_layout(yaxis_tickformat=".0%", yaxis_range=[0, 1.1], xaxis_title=LABELS[feature])
        st.plotly_chart(style(fig, 420), width="stretch")

    st.subheader("Correlation between numeric features")
    corr = df[config.NUMERIC_FEATURES + [config.TARGET]].corr().round(2)
    corr.index = corr.columns = [LABELS[c] for c in corr.columns]
    fig = px.imshow(corr, text_auto=True, color_continuous_scale=DIVERGING, zmin=-1, zmax=1, aspect="auto")
    st.plotly_chart(style(fig, 480), width="stretch")

# --------------------------------------------------------------------------- #
# Model performance
# --------------------------------------------------------------------------- #
with tab_model:
    reg, clf = metrics["regression"], metrics["classification"]
    st.subheader(f"Score prediction — {reg['best_model']}")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("R² (test)", f"{reg['test']['r2']:.3f}")
    m2.metric("MAE (test)", f"{reg['test']['mae']:.2f} pts")
    m3.metric("RMSE (test)", f"{reg['test']['rmse']:.2f} pts")
    m4.metric("Within ±5 points", f"{reg['test']['within_5_points_pct']:.0f}%")

    cv = pd.DataFrame(
        [
            {
                "Model": n,
                "CV RMSE": r["rmse_mean"],
                "± std": r["rmse_std"],
                "CV MAE": r["mae_mean"],
                "CV R²": r["r2_mean"],
            }
            for n, r in reg["cv"].items()
        ]
    ).sort_values("CV RMSE")
    left, right = st.columns(2)
    with left:
        fig = px.bar(
            cv,
            x="CV RMSE",
            y="Model",
            orientation="h",
            error_x="± std",
            title=f"{config.CV_FOLDS}-fold cross-validation RMSE (lower is better)",
            color=np.where(cv["Model"] == reg["best_model"], "Selected", "Candidate"),
            color_discrete_map={"Selected": BLUE, "Candidate": "#b6d5f8"},
            labels={"color": ""},
        )
        fig.update_layout(yaxis={"categoryorder": "total descending"})
        st.plotly_chart(style(fig), width="stretch")
        st.dataframe(cv.round(3), hide_index=True, width="stretch")
    with right:
        preds = regressor.predict(test_df[config.FEATURES])
        pv = pd.DataFrame({"Actual": test_df[config.TARGET].to_numpy(), "Predicted": preds})
        fig = px.scatter(
            pv,
            x="Actual",
            y="Predicted",
            opacity=0.7,
            color_discrete_sequence=[BLUE],
            title="Predicted vs actual (held-out test set)",
        )
        fig.update_traces(marker=dict(size=8, line=dict(width=1, color="white")))
        lo, hi = float(pv.min().min()), float(pv.max().max())
        fig.add_trace(
            go.Scatter(
                x=[lo, hi],
                y=[lo, hi],
                mode="lines",
                name="Perfect prediction",
                line=dict(color=GRAY, dash="dash", width=2),
            )
        )
        st.plotly_chart(style(fig), width="stretch")

    left, right = st.columns(2)
    with left:
        pv["Residual"] = pv["Actual"] - pv["Predicted"]
        fig = px.histogram(
            pv, x="Residual", nbins=25, color_discrete_sequence=[BLUE], title="Prediction errors (actual − predicted)"
        )
        fig.update_traces(marker_line_width=1, marker_line_color="white")
        fig.update_layout(yaxis_title="Students")
        st.plotly_chart(style(fig), width="stretch")
    with right:
        imp = pd.DataFrame(metrics["feature_importance"])
        imp["Feature"] = imp["feature"].map(LABELS)
        fig = px.bar(
            imp.sort_values("importance"),
            x="importance",
            y="Feature",
            orientation="h",
            error_x="std",
            color_discrete_sequence=[BLUE],
            title="Feature importance (increase in RMSE when shuffled)",
            labels={"importance": "RMSE increase (points)"},
        )
        st.plotly_chart(style(fig), width="stretch")

    st.divider()
    st.subheader(f"Pass / fail prediction — {clf['best_model']}")
    t = clf["test"]
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Balanced accuracy", f"{t['balanced_accuracy']:.2f}")
    k2.metric("At-risk students caught", f"{t['fail_recall']:.0%}", help="Recall on students who actually failed")
    k3.metric("ROC AUC", f"{t['roc_auc']:.2f}")
    k4.metric("Accuracy", f"{t['accuracy']:.2f}")
    left, right = st.columns(2)
    with left:
        cm = np.array(t["confusion_matrix"])
        fig = px.imshow(
            cm,
            text_auto=True,
            color_continuous_scale=SEQ_BLUES,
            x=["Predicted fail", "Predicted pass"],
            y=["Actual fail", "Actual pass"],
            title="Confusion matrix (test set)",
        )
        fig.update_coloraxes(showscale=False)
        st.plotly_chart(style(fig), width="stretch")
    with right:
        st.markdown(
            f"""
**How to read this**

- About **{df[config.PASS_TARGET].mean():.0%}** of students pass, so plain accuracy is misleading —
  a model that always says *pass* would score {df[config.PASS_TARGET].mean():.0%}.
- The classifier is trained with **balanced class weights** and selected by
  **balanced accuracy**, so it focuses on finding students at risk of failing.
- It catches **{t["fail_recall"]:.0%}** of failing students; some passing students are
  flagged too, which is acceptable for an early-warning tool.
"""
        )
        cvc = pd.DataFrame(
            [
                {
                    "Model": n,
                    "CV balanced acc.": r["balanced_accuracy_mean"],
                    "CV ROC AUC": r["roc_auc_mean"],
                    "CV F1": r["f1_mean"],
                }
                for n, r in clf["cv"].items()
            ]
        )
        st.dataframe(cvc.round(3), hide_index=True, width="stretch")

# --------------------------------------------------------------------------- #
# Single prediction
# --------------------------------------------------------------------------- #
with tab_predict:
    st.subheader("Predict a student's performance")
    with st.form("predict_form"):
        c1, c2, c3 = st.columns(3)
        with c1:
            study = st.slider(LABELS["study_hours_per_week"], 0.0, 40.0, 12.0, 0.5)
            attendance = st.slider(LABELS["attendance_pct"], 30.0, 100.0, 85.0, 1.0)
            previous = st.slider(LABELS["previous_score"], 20.0, 100.0, 65.0, 1.0)
        with c2:
            sleep = st.slider(LABELS["sleep_hours"], 3.5, 11.0, 7.0, 0.5)
            assignments = st.slider(LABELS["assignments_completed_pct"], 10.0, 100.0, 80.0, 1.0)
            tutoring = st.slider(LABELS["tutoring_sessions_per_month"], 0, 12, 1)
        with c3:
            parental = st.selectbox(LABELS["parental_education"], config.CATEGORY_LEVELS["parental_education"], index=1)
            motivation = st.selectbox(LABELS["motivation_level"], config.CATEGORY_LEVELS["motivation_level"], index=1)
            internet = st.radio(LABELS["internet_access"], ["Yes", "No"], horizontal=True)
            extra = st.radio(LABELS["extracurricular"], ["No", "Yes"], horizontal=True)
        submitted = st.form_submit_button("Predict", type="primary", width="stretch")

    student = {
        "study_hours_per_week": study,
        "attendance_pct": attendance,
        "previous_score": previous,
        "sleep_hours": sleep,
        "assignments_completed_pct": assignments,
        "tutoring_sessions_per_month": float(tutoring),
        "parental_education": parental,
        "motivation_level": motivation,
        "internet_access": internet,
        "extracurricular": extra,
    }
    result = predict_student(student, regressor, classifier)

    r1, r2, r3 = st.columns([1, 1, 1])
    r1.metric(
        "Predicted final score",
        f"{result['predicted_score']:.1f} / 100",
        help=f"Typical error ±{metrics['regression']['test']['mae']:.1f} points (test MAE)",
    )
    r2.metric("Predicted grade", result["predicted_grade"])
    r3.metric("Probability of passing", f"{result['pass_probability']:.0%}")
    if result["pass_probability"] < 0.5:
        st.error("⚠️ **At risk** — this student is more likely to fail than pass. Consider early support.")
    elif result["pass_probability"] < 0.75:
        st.warning("⚡ **Borderline** — passing is likely but not certain.")
    else:
        st.success("✅ **On track** — this student is very likely to pass.")

    st.markdown("#### What-if analysis — which change helps most?")
    changes = {
        "study_hours_per_week": 5.0,
        "attendance_pct": 10.0,
        "assignments_completed_pct": 10.0,
        "tutoring_sessions_per_month": 2.0,
        "sleep_hours": 1.0 if sleep < 7.5 else -1.0,
    }
    wi = pd.DataFrame(what_if(student, regressor, changes))
    if wi.empty:
        st.info("This student is already at the maximum for every adjustable habit.")
    else:
        wi["Change"] = [
            f"{LABELS[f]}: {a:g} → {b:g}" for f, a, b in zip(wi["feature"], wi["from"], wi["to"], strict=True)
        ]
        fig = px.bar(
            wi.sort_values("score_change"),
            x="score_change",
            y="Change",
            orientation="h",
            color_discrete_sequence=[BLUE],
            text=wi.sort_values("score_change")["score_change"].map("{:+.1f}".format),
            labels={"score_change": "Predicted score change (points)", "Change": ""},
        )
        fig.update_traces(textposition="outside", cliponaxis=False)
        st.plotly_chart(style(fig, 300), width="stretch")
    if submitted:
        st.toast("Prediction updated")

# --------------------------------------------------------------------------- #
# Batch prediction
# --------------------------------------------------------------------------- #
with tab_batch:
    st.subheader("Predict for a whole class")
    st.markdown(
        "Upload a CSV with these columns: "
        + ", ".join(f"`{c}`" for c in config.FEATURES)
        + ". Extra columns (e.g. `student_id`) are kept."
    )
    template = df[["student_id"] + config.FEATURES].head(5)
    st.download_button("Download a template CSV", template.to_csv(index=False), "template.csv", "text/csv")
    upload = st.file_uploader("Upload CSV", type="csv")
    if upload is not None:
        try:
            batch = pd.read_csv(upload)
            out = predict_frame(batch, regressor, classifier)
        except Exception as exc:  # show a friendly message instead of a traceback
            st.error(f"Could not score this file: {exc}")
        else:
            b1, b2, b3 = st.columns(3)
            b1.metric("Students scored", len(out))
            b2.metric("Average predicted score", f"{out['predicted_score'].mean():.1f}")
            b3.metric("Flagged at risk", int((out["predicted_pass"] == "Fail").sum()))
            pred_cols = ["predicted_score", "predicted_grade", "pass_probability", "predicted_pass"]
            lead = [c for c in ["student_id"] if c in out.columns] + pred_cols
            out = out[lead + [c for c in out.columns if c not in lead]]
            st.dataframe(
                out.sort_values("pass_probability"),
                hide_index=True,
                width="stretch",
                column_config={
                    "pass_probability": st.column_config.ProgressColumn(
                        "Pass probability", min_value=0.0, max_value=1.0, format="%.2f"
                    )
                },
            )
            st.download_button(
                "Download predictions", out.to_csv(index=False), "predictions.csv", "text/csv", type="primary"
            )
