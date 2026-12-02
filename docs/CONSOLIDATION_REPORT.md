# Consolidation report (2026-12-01)

Goal: **one** organised project with all features working together, duplicates and obsolete files removed,
and an Android app that runs directly on a phone.

## Audit: what the project contained

| Part | Folder | Status before | Status after |
|---|---|---|---|
| ML package (data, training, evaluation, prediction) | `src/student_performance` | ✅ in use | ✅ the single source for every prediction (server, website, Android) |
| Web platform (API, accounts, admin, doctor, apps) | `src/student_platform` | ✅ in use | ✅ main application |
| Website (frontend) | `src/student_platform/static` | ✅ in use | ✅ the **only** frontend; also packaged into the Android app at build time |
| Streamlit dashboard | `app.py`, `.streamlit/` | ⚠️ a second, separate UI duplicating most platform features | ❌ removed after merging its unique features (below) |
| Android app | `apps/android` | ⚠️ only worked with a running server | ✅ works on its own (**on-phone mode**) or with a school server |
| Windows app | `apps/desktop` | ✅ client of the same backend | ✅ kept (no changes needed) |
| Startup scripts / doctor | `*.bat`, `*.sh`, `src/student_platform/doctor.py` | ✅ | ✅ kept |
| Deployment | `Dockerfile`, `render.yaml` | ✅ | ✅ kept; image is smaller without Streamlit/Plotly |

## Merged into the main application

| From | Feature | Where it lives now |
|---|---|---|
| Streamlit "Explore" tab | Each factor against the average final score and pass rate | Website → *How it works → Explore the data* (`GET /api/model/explore`) |
| Streamlit "Explore" tab | Correlations with the final score | same page (*Which factors move with the score*) |
| Streamlit "Overview" tab | Distribution of final scores, data-quality summary | same page |
| Streamlit "Model performance" tab | Prediction errors (actual − predicted) | same page (*How far off are the predictions?*) |
| Streamlit "Predict" / "Batch" tabs | already in the platform (Predict page, Admin → Settings → Batch prediction) | unchanged |
| Website + ML package | Complete offline version of the student features | Android app on-phone mode (website bundled in the APK + native Kotlin engine + private SQLite) |

## Duplicates removed

| Duplicate | Resolution |
|---|---|
| Two what-if implementations (`student_performance.predict.what_if` one-call-per-change, `ml_service.what_if_analysis` batched) | One batched implementation in the ML package; the platform calls it. Steps moved to `config.WHAT_IF_STEPS`. |
| Grade bands hard-coded again in `ml_service.insights` (`pd.cut` with fixed bins) | Uses `config.GRADE_BOUNDARIES` via `score_to_grade` |
| A second frontend in the Android app | The APK copies `src/student_platform/static` at build time (`copyWebAssets` Gradle task): no second copy in the repository |
| A second ML implementation on the phone | Not hand-written: `apps/android/tools/export_model.py` exports the trained scikit-learn models, and a unit test proves the phone's answers match Python's for 200 students |

## Files removed (each checked for dependencies first)

| File | Why it was safe to remove |
|---|---|
| `app.py` | Streamlit dashboard; its unique analyses were merged into the platform first. Nothing imported it. |
| `.streamlit/config.toml` | Only used by `app.py` |
| `tests/test_app.py` | Tested only `app.py` |
| `docs/overview.png`, `docs/model.png`, `docs/predict.png` | Screenshots of the old dashboard; referenced nowhere |
| `src/student_platform/static/icons/icon-1024.png`, `maskable-1024.png` | Intermediate files for making the Windows icon; not used at runtime |
| `streamlit`, `plotly` (requirements) | Only `app.py` used them. Smaller install and Docker image. |

Kept on purpose: `.sh` scripts (the Linux/macOS versions of the `.bat` scripts), `docs/DIAGNOSTIC_REPORT.md`
(history of the original project), `data/student_performance.csv` and `reports/metrics.json` (used at runtime),
`.env.example`. Never touched: databases (`instance/`), `.env`, backups, uploaded releases.

Build output (`apps/android/app/build`, `apps/desktop/dist`, `node_modules`, `models/*.joblib`, logs) is
created on demand and ignored by Git; none of it is in the repository.

## Errors found and fixed in this round

1. **The Android app couldn't be used without a deployed server.** Added on-phone mode: the website runs from
   inside the APK (`https://appassets.androidplatform.net`), API calls go to a native Kotlin engine
   (`LocalApi`, `LocalModel`, `LocalStore`) through the app's JavaScript bridge, and data is stored in a private
   SQLite database. Works in airplane mode.
2. **Old Android WebViews dropped a whole CSS rule** when it also contained `:focus-visible` (Chromium 83), which
   showed an outline around page titles. Split into separate rules.
3. **The zero line of narrow-screen charts crossed the label text.** It's now drawn only beside each bar.
4. **The Android web-asset copy put scripts in the wrong folder** (`web/js/` instead of `web/static/js/`), found by
   listing the APK. Fixed in the Gradle task.
5. **Long lines in the new export script** failed lint. Formatted.

## Backend integration status

| Mode | Backend | Status |
|---|---|---|
| Website / installed web app | FastAPI server + PostgreSQL (production) or SQLite (local) | ✅ tested (77 automated tests, browser tests) |
| Android, **on this phone** | Built in: Kotlin API with the same paths and response shapes, the exported model, SQLite on the phone | ✅ tested on an Android 11 emulator in **airplane mode** |
| Android, **connected to school** | The same FastAPI server as the website (one database for all clients) | ✅ tested earlier on the emulator (register, notifications, updates) |
| Windows app | The same FastAPI server | ✅ logic tested on Linux; installer built |

In on-phone mode only one person's features exist (predictions, history, insights, data exploration, profile).
Accounts, admin tools, notifications and app releases need a school server, and the app says so instead of showing
buttons that can't work. A student can switch to a school server at any time from *My profile*.
