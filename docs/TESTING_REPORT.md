# Testing report

Everything below was executed during development on 2026-11-30 (Linux, Python 3.13, PostgreSQL 16.15,
Chromium via Playwright, Docker 29). "Not tested" items are listed honestly at the end.

## Summary

| Area | How it was tested | Result |
|---|---|---|
| Automated test suite (SQLite) | `pytest`: 70 tests (ML 30, platform 40) | ✅ 70 passed |
| Platform tests on PostgreSQL | `TEST_DATABASE_URL=postgresql://… pytest tests/test_platform_*.py` | ✅ 40 passed |
| Code quality | `ruff check` + `ruff format --check` | ✅ clean |
| Application startup | Launcher `start` from a different folder, `status`, second `start` (already running), `stop`, `restart` | ✅ |
| Port conflict | Another program on port 8000, then `start` | ✅ moved to 8001 automatically and reported `[FIXED]` |
| Installation / setup | `cli init` on a fresh checkout: `.env` with random secret, tables, model | ✅ |
| Reported CMD bug | Replaced `train.py` with the package module, reproduced `ImportError: attempted relative import…`, ran the doctor with `--fix` | ✅ restored (byte-identical to the original), backup kept, `python train.py` works |
| Registration / login / logout | API tests + browser end-to-end | ✅ |
| Password reset | Request → link (dev outbox) → reset → old password rejected → link single-use → expired link rejected → sessions revoked | ✅ |
| Security controls | Hashing, lockout after 5 failures, rate limits, CSRF header + Origin, security headers, secure `__Host-` cookie in production, docs hidden in production, path traversal on backup download, input validation (ranges, unknown fields, `<script>`) | ✅ |
| Student data privacy | Tests: other students get 404 for read/delete; lists show only own data. Load test: **390 cross-student access attempts, 0 leaks** | ✅ |
| Admin permissions | Every admin endpoint returns 403 for students; the admin page redirects students away; deactivation signs out and blocks login; admin can't deactivate self | ✅ |
| Multi-user access | 40 simulated students registering + 4 predictions + history **at the same moment** | ✅ 40/40 succeeded in 9.9 s (≈16 predictions/s on one worker) |
| Admin features | Stats, student search, activate/deactivate, health, doctor run, logs, audit log, settings (registration closed blocks sign-up, banner shows), backups (create/list/download), batch CSV scoring | ✅ |
| Frontend (desktop) | Playwright: every student and admin page, form validation messages, charts | ✅ no JavaScript errors, no Content-Security-Policy violations |
| Mobile responsiveness | iPhone 13 emulation: all 10 pages measured for horizontal overflow; menu open/close; dark mode | ✅ no overflow on any page |
| Error handling | Invalid input → friendly 422 messages; unreachable database → doctor ERROR with a fix; server error → generic message + reference id in the log | ✅ |
| System Doctor | Unit tests per repair; full run with repairs; run from the admin panel; run inside the production container | ✅ 0 errors locally and in production (one correct warning: SMTP not configured) |
| Production build | `docker build`, then `docker run` with `APP_ENV=production` + PostgreSQL | ✅ refuses to start without `SECRET_KEY`; with it: healthy, first admin bootstrapped, secure cookie, Docker health check `healthy`, runs as non-root |
| Original Streamlit dashboard | Existing headless `AppTest` tests | ✅ still passing |

## Bugs found by testing and fixed

1. Empty `DATABASE_URL=` in `.env` broke the database connection. It now falls back to the default.
2. The doctor's `.env` repair could write to a stale path. The re-check caught it; fixed.
3. In production the doctor reported a false "login broken" error (HTTPS-only cookie over an HTTP self-test).
   It now tests over HTTPS; regression test added.
4. In production the doctor flagged missing `.bat` scripts and `.env` (not used on cloud hosts). Fixed.
5. **Per-IP rate limits would have blocked a whole class** sharing one school IP after 10 sign-ups. Raised to
   classroom scale; per-account limits and lockout are unchanged.
6. What-if analysis ran the model 5 extra times per prediction; now one batched call (same results,
   ~85 ms → ~10 ms).
7. Mobile: long chart labels were clipped; misaligned stat cards; focus outline on headings; fractional
   ticks on count charts; overlapping chart labels. All fixed and re-checked in screenshots.
8. Email validation: `.test` addresses are rejected by design. The admin CLI now validates emails the same way
   the website does, so an admin can't be created with an address that can never log in.

## Not tested here (needs your environment)

| Item | Why | What to do |
|---|---|---|
| **`.bat` scripts on Windows** | No Windows machine in the test environment. The scripts are thin wrappers around the Python launcher, which *was* tested; batch syntax was reviewed and line endings are CRLF. | Run `setup.bat`, `start.bat`, `stop.bat`, `health-check.bat` once and report any message |
| **Live cloud deployment** | Needs your hosting account | Follow [DEPLOYMENT.md](DEPLOYMENT.md), then Admin → System → Run check |
| **Real email sending** | Needs SMTP credentials | Configure `SMTP_*` and use "Forgot password?" once |
| **`postgresql-client` step of the Dockerfile** | The test sandbox can't reach Debian package mirrors; the image was built with `INSTALL_PG_CLIENT=0` | Builds on real hosts normally (default `INSTALL_PG_CLIENT=1`) |
| **GitHub Actions CI** | Runs when the branch is pushed | Check the Actions tab after the push |
| Dependency vulnerability scan | `pip-audit` not run | Optional: `pip install pip-audit && pip-audit -r requirements.txt` |
| Screen-reader testing | Not done with a real screen reader | Semantic HTML, labels, live regions and focus management are in place |

## Remaining issues and limits

- Rate limits are stored in memory per process. With several workers or instances, use a shared store (Redis).
- No database migrations (Alembic) yet: new tables are created automatically, but changing existing columns
  later needs a migration step.
- The bundled data is synthetic, so accuracy figures describe that data, not real students.
- Free hosting tiers sleep when idle (slow first visit) and have database limits; use a paid tier for daily school use.
- The System Doctor is rule-based (deterministic checks with explanations), not an AI language model.
