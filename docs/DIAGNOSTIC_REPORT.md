# Diagnostic report (Phase 1 inspection)

Inspection of the project as it stood on `main` (v1.0.0, commit `acf8c95`) before the platform upgrade,
plus the startup error reported from a Windows PC.

## What existed

| Area | State before the upgrade |
|---|---|
| Frontend | Streamlit dashboard (`app.py`): 5 tabs (overview, explore, model performance, predict + what-if, batch CSV). Single user, no login. |
| Backend | None. Streamlit ran the model in-process; no API. |
| Database | None. Data was a CSV file; nothing was stored per user. |
| ML package | `src/student_performance/`: data cleaning, preprocessing pipeline, model training/selection, evaluation, prediction. Working and tested. |
| Authentication | None. Anyone with the URL saw everything. |
| Admin | None. |
| Configuration | No environment configuration or `.env`; paths hard-wired relative to the project. |
| Startup | Manual: `pip install ...`, `python train.py`, `streamlit run app.py`, all from the right folder. |
| Tests / CI | 30 pytest tests, GitHub Actions (lint, train, test). All passing. |
| Deployment | None; it only ran on the laptop where it was started. |

## Problems found

| # | Problem | Severity | Resolution |
|---|---|---|---|
| 1 | **`python train.py` crashed on Windows** with `ImportError: attempted relative import with no known parent package`. The local `train.py` had been replaced by the contents of `src/student_performance/train.py` (line 27 `from . import config`), the package's internal module, which can't be run directly. | Error | The System Doctor now detects a broken `train.py`, restores the correct launcher and keeps the broken file as a `.bak` backup. `setup.bat` installs the project as a package, so imports no longer depend on the working folder. |
| 2 | Commands only worked when CMD was opened **in the project folder**. | Error | Every `.bat` script starts with `cd /d "%~dp0"`, and the launcher resolves all paths from its own location. Starting from any folder or drive works. |
| 3 | Several manual commands were needed to start, and nothing checked that packages were installed. | Warning | One-click `setup.bat` / `start.bat`. The launcher checks Python version, packages and project files first and explains what to do. |
| 4 | Packages were installed into the global Python and could conflict with other projects. | Warning | `setup.bat` creates a private `.venv`. |
| 5 | A busy port (another program on 8501/8000) stopped the app. | Error | The launcher detects a busy port and moves to the next free one automatically. The doctor can make the change permanent in `.env`. |
| 6 | No accounts or privacy: everyone saw the same thing, and nothing was saved per student. | Missing feature | Accounts, sessions, private per-student history, admin panel. |
| 7 | No server: the app was only reachable while the laptop was on. | Missing feature | FastAPI backend + PostgreSQL, Docker image and Render blueprint for cloud hosting. |
| 8 | Trained model files are tied to library versions; a mismatch makes predictions unreliable. | Warning | The doctor treats a scikit-learn version-mismatch warning as an error and retrains. |
| 9 | No configuration management or secrets handling. | Security | `.env` / host environment variables, `.env.example`, and production refuses to start with a weak `SECRET_KEY`. |
| 10 | No logging, monitoring or backups. | Missing feature | Rotating log file, admin log viewer, request metrics, audit log, database backups. |

## Bugs found and fixed during the upgrade itself

Found by the tests and the doctor while building the platform. Each was fixed and re-tested:

- An empty `DATABASE_URL=` in `.env` was treated as a database address instead of "use the default".
- Pandas reads the text `None` as missing, so the "None" parental-education level was silently lost (fixed earlier in v1; still covered by a regression test).
- The doctor's repair for `.env` wrote to a stale path in one situation. The re-check caught it.
- In production, the doctor's self-test spoke plain HTTP while the session cookie is HTTPS-only, which gave a false "login broken" error. It now tests over HTTPS.
- On phones, long chart labels were cut off. Labels now move above the bars on narrow screens.
