# 🎓 Student Performance Platform

A multi-user web platform where students predict their exam performance, track their progress privately, and
see which habits would help most. Teachers and admins manage accounts and monitor the system.
It includes a self-repairing **Student System Doctor** and one-click Windows startup.

Built with **Python · FastAPI · SQLAlchemy · PostgreSQL/SQLite · Pandas · Scikit-learn**, with Android (Kotlin) and
Windows (Electron) apps.

![Student dashboard](docs/platform-dashboard.png)

## What's inside

**For students**
- Register, log in, log out, forgot/reset password, change password, delete account
- **New prediction:** predicted final score, grade, chance of passing, and a status (on track, borderline or at risk)
- **What-if analysis:** how much each habit change (study hours, attendance, tutoring…) would raise the score
- **Private history and dashboard** with a progress chart. No other student can see your data.
- **How it works:** model accuracy and the factors that matter most
- **AI Brain:** a personal study chatbot in English, हिन्दी and Hinglish, with optional memory (local Ollama or Claude; see [docs/AI_BRAIN.md](docs/AI_BRAIN.md))
- Works on phones, tablets and desktops, in light and dark mode

**For administrators**
- Student list with search, activate/deactivate accounts, platform statistics
- System health: uptime, response times, errors, database and model status
- **Student System Doctor** from the browser, error-log viewer, security-event log
- Settings: open/close registration, announcement banner, account deletion
- Database backups, and batch prediction for a whole class from a CSV file

**Student System Doctor** (`health-check.bat` or Admin → System) checks 12 areas: frontend, backend,
database, API, CMD and scripts, dependencies, configuration, ports, authentication, security, performance
and the ML model. It explains each problem in plain language, **repairs safe problems automatically**,
**asks before risky ones**, re-tests after every repair, and reports `HEALTHY` / `WARNING` / `ERROR` / `FIXED`.

![System doctor in the admin panel](docs/platform-admin-doctor.png)

## Apps for phones, tablets and computers

Students click **Download app** on the platform and get the right option for their device. Every version uses
the same backend, so one account works everywhere:

| | |
|---|---|
| **Android app** | Kotlin app (`apps/android`, 1.6 MB APK). **Works on its own on the phone** (no server or internet), or connected to the school platform with notifications and updates. APK: see [Releases](https://github.com/Gagan2808/Student-Performance-Predictor/releases) and [docs/APPS.md](docs/APPS.md) |
| **Windows app** | Electron app (`apps/desktop`), one-click installer with desktop shortcut, uninstaller, verified auto-updates |
| **Install from browser** | Installable web app (PWA) on Android, iPhone/iPad, Chromebook, Mac, Windows; offline page; "Update now" |
| **Any browser** | Nothing to install |

Admins publish new app versions in **Admin → Apps** (validated uploads, publish/withdraw, release notes,
student notifications, download statistics). Guide: **[docs/APPS.md](docs/APPS.md)**.

## Quick start (Windows)

1. Install Python 3.12 from python.org and tick **"Add python.exe to PATH"**.
2. Download this project (**Code → Download ZIP**) and extract it.
3. Double-click **`setup.bat`** (first time), then **`start.bat`**.

| Script | Purpose |
|---|---|
| `setup.bat` | One-time install: `.venv`, packages, `.env`, database, model, admin account |
| `start.bat` / `stop.bat` / `restart.bat` | Start (opens the browser), stop, restart |
| `health-check.bat` | Student System Doctor: check and repair |

Linux/macOS: `./setup.sh`, `./start.sh`, `./stop.sh`, `./health-check.sh`.
Full guide: **[docs/INSTALLATION.md](docs/INSTALLATION.md)**.

## Put it online for every student

Students only need a browser once the platform is hosted. The repository includes a `Dockerfile` and a
Render blueprint (`render.yaml`) that creates the website and a PostgreSQL database together, with HTTPS.
Step by step: **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

## Results (held-out test set, 200 students)

| Task | Model | Metrics |
|---|---|---|
| Final score | Gradient Boosting | R² **0.71**, typical error **±4.3 points** |
| Pass / fail | Logistic Regression (balanced) | Balanced accuracy **0.75**, ROC AUC **0.87**, catches **70%** of failing students |

> The bundled data is **synthetic** (generated with realistic patterns). Replace
> `data/student_performance.csv` with real data that has the same columns, then run `python train.py`.

## Project structure

```
├── setup.bat start.bat stop.bat restart.bat health-check.bat   # Windows one-click scripts (+ .sh versions)
├── Dockerfile  render.yaml  .env.example                       # deployment and configuration
├── train.py                       # retrain the models
├── src/student_performance/       # ML package: data, preprocessing, training, evaluation, prediction
├── src/ai_brain/                  # AI Brain add-on: language detection, Ollama/Claude providers, fallback
├── src/student_platform/          # web platform
│   ├── main.py                    # FastAPI app, security middleware, health endpoint
│   ├── routers/                   # auth.py, student.py, admin.py (REST API)
│   ├── routers/ai.py  ai_models.py # AI Brain routes (/api/ai) and its own tables
│   ├── models.py  db.py           # database tables (SQLAlchemy)
│   ├── security.py                # password hashing, tokens, rate limiting
│   ├── doctor.py                  # Student System Doctor
│   ├── launcher.py  cli.py        # start/stop/status; init, create-admin, backup
│   └── static/                    # responsive web app (HTML/CSS/JS, no build step)
├── apps/android/                  # Android app (Kotlin, Gradle)
├── apps/desktop/                  # Windows app (Electron, NSIS installer)
├── tests/                         # 107 Python tests (30 for the AI Brain) + Android unit tests
└── docs/                          # installation, deployment, architecture, reports
```

## Documentation

| Document | Contents |
|---|---|
| [INSTALLATION.md](docs/INSTALLATION.md) | Install and run locally, scripts, troubleshooting |
| [DEPLOYMENT.md](docs/DEPLOYMENT.md) | Cloud hosting, environment variables, email, domain, HTTPS, backups |
| [APPS.md](docs/APPS.md) | Android, Windows and browser-installed apps: installing, publishing releases, building, signing |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it fits together, data model, security measures |
| [DIAGNOSTIC_REPORT.md](docs/DIAGNOSTIC_REPORT.md) | Inspection of the original project and what was fixed |
| [CONSOLIDATION_REPORT.md](docs/CONSOLIDATION_REPORT.md) | Merged features, removed duplicates and files, fixes, backend status |
| [AI_BRAIN.md](docs/AI_BRAIN.md) | AI Brain chatbot add-on: set-up (Ollama / Claude), privacy, safety, API, test report |
| [TESTING_REPORT.md](docs/TESTING_REPORT.md) | What was tested, results, and remaining issues |

## Development

```bash
pip install -r requirements-dev.txt && pip install -e . --no-deps
python -m student_platform.cli init
pytest                     # all tests (SQLite)
TEST_DATABASE_URL=postgresql://user:pass@localhost/db pytest tests/test_platform_*.py   # PostgreSQL
ruff check . && ruff format --check .
```

## License

MIT. See [LICENSE](LICENSE).
