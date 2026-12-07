# PROJECT_STATE

Current state of the Student Performance Predictor / Student Platform. **Update this file after every piece of work**
(see `AGENTS.md`, section 9). Last updated: 2026-12-07.

## Summary
Multi-user web platform (FastAPI + SQLAlchemy, SQLite or PostgreSQL) that predicts a student's final score with a
scikit-learn model, with student and admin areas, a System Doctor, launcher scripts, an AI Brain study chatbot,
an Android app, a Windows app and a PWA. Owner: Gagan2808.

## Branches
| Branch | State |
|---|---|
| `main` | Stable, the only long-lived branch. Contains everything below under "Done". Never commit to it directly. |
| `ci/pr-validation` | Pushed, **not merged**: PR Validation workflow (11 jobs, all green on its last run), browser tests in `tests/e2e/`, bandit suppressions, PR template, `docs/PR_VALIDATION.md`. Waiting for the owner's decision. |
| `change/agent-rules-and-project-docs` | Merged into `main` (PR #3): `AGENTS.md`, `CLAUDE.md`, `PROJECT_STATE.md`, `CHANGELOG.md`. |
| `change/agents-pr-rules` | Draft PR: updated PR rules in `AGENTS.md` (reuse existing PR, skip build/release/dependabot, no edits to `AGENTS.md` without the owner). |

## Done (on `main`)
- ML model, data pipeline, tests (original Streamlit analysis consolidated into the platform).
- Accounts, login, roles, student pages (dashboard, predict, history, insights, profile, notifications), admin panel.
- System Doctor, launcher (start/stop/restart/health), `.bat` and `.sh` scripts, Dockerfile, `render.yaml`.
- Download system: Android APK (WebView + on-phone mode), Windows Electron installer, PWA, update feeds.
- AI Brain add-on: English / Hindi / Hinglish chat, Ollama or cloud model, optional memory, own tables, rate limits.
- 107 Python tests pass locally (SQLite); PostgreSQL run passes for the platform and AI tests.

## Open work / not finished
- Publish the Android APK as a public GitHub Release (steps in `docs/APPS.md`) — owner action.
- Try the AI Brain once with a real model (Ollama or a cloud key) on the owner's PC. Tests only use a labelled stand-in.
- Windows installer and `.bat` scripts are untested on real Windows.
- `electron-updater` 6.3.9 has a high-severity advisory (fixed in 6.8.11+); upgrade needs a Windows test. Not changed yet.
- Decide on merging `ci/pr-validation`, and whether to require its "PR gate" check on `main`.

## Known issues
None recorded beyond the open work above.

## How to run (quick)
`python -m student_platform.cli init` → `python -m student_platform.launcher start` → open http://127.0.0.1:8000.
Checks: see `AGENTS.md`, section 8.

## Next steps
1. Owner reviews and merges the draft PRs when satisfied.
2. Owner tests the AI Brain with a real model and the apps on real devices.
