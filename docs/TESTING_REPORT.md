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

## App download & installation system (2026-12-01)

| Area | How it was tested | Result |
|---|---|---|
| Automated tests | `pytest`: 79 tests on SQLite (incl. 10 for releases, downloads, update feeds, notifications, PWA); 49 platform tests on PostgreSQL 16 | ✅ all passed |
| Upload validation | Real APK and real 82 MB installer accepted; text file renamed `.apk`, unsigned APK, APK renamed `.exe`, truncated `MZ` file, duplicate version, bad version all **rejected** | ✅ |
| **Android app: build** | Gradle 8.14 / AGP 8.13: debug APK, release APK (R8-shrunk, 0.8 MB) and Play bundle (AAB); `apksigner verify` (v2 signature), `zipalign -c`, `aapt2 dump badging` (targetSdk 35), bridge methods kept after shrinking | ✅ |
| **Android app: on a device** | Android 11 emulator (software CPU emulation): install → splash → server setup (address checked) → platform loads → **registered a student through the app UI** → account and session appear in the shared database, marked `StudentPlatformApp/android/1.0.0` | ✅ |
| Android notifications | Admin sent an announcement on the website → background worker (forced run) → **real system notification** "Mock exam on Friday" in the notification shade | ✅ |
| Android updates | Admin published a genuine 1.1.0 APK → app showed "Version 1.1.0 is available (you have 1.0.0)" with the release notes | ✅ |
| Android release build | Installs and starts; **refuses plain http** ("only connects over https://"); **upgrades in place 1.0.0 → 1.1.0** (same key); downgrade refused; uninstalls cleanly | ✅ |
| **Windows app: build** | `npm run dist:win` → `StudentPlatform-Setup-1.0.0.exe` (one-click NSIS, 82 MB); contents inspected (app archive, Electron runtime, `app.asar`); `.exe` icon (7 sizes) and version info set | ✅ |
| Windows app logic | Same code run on Linux under a virtual display (Playwright + Electron): setup screen; invalid, public-http and non-platform addresses rejected with clear messages; connects; app user agent and bridge present; "Download app" hidden inside the app; register and login; notification permission granted only to the platform; navigation to other sites blocked; server down → offline page → back automatically; restart keeps server and login | ✅ |
| Windows update feed | `latest.yml` served with the uploaded installer's SHA-512, and the file is downloadable at the feed URL (pytest) | ✅ |
| **PWA** | Chromium: no installability errors, manifest parsed without errors, service worker active; cache holds 11 static files and **0 API responses**; offline → offline page → recovers by itself; new deploy → "Update now" bar → nothing switches until clicked → reloads on the new version | ✅ |
| Download page | Pixel 7, iPhone 13, Windows, Mac, Linux/Firefox: correct recommendation each time (Android app / browser install with Safari steps / Windows app / browser install / Firefox advice); no Mac button (no Mac build); other devices' installers only in a collapsed section; downloads arrive with the **same SHA-256 the page shows**; no horizontal overflow on phones | ✅ |
| Admin App management | Uploaded the real Windows installer through the page (progress bar), published with "Notify all students", availability switches, download statistics | ✅ |
| Notifications | Bell count, list, mark-as-read; admin announcement validation (no external links, no markup); students can't send | ✅ |

### Bugs found by this testing and fixed

1. **Older Android WebViews (Chromium 83, Android 11 without updates) couldn't run the site**: the `||=`
   operator and `replaceChildren()` aren't supported there. Fixed, with a polyfill and a regression test.
2. **A cached broken script could get stuck on devices**: the service worker served `/static/` files cache-first,
   and the "Update now" button lived in the stuck script. Fixed by serving scripts and styles from versioned
   addresses (`/v/<fingerprint>/static/...`).
3. "Update now" did nothing on a visitor's first-ever page load. It now reloads whenever the student chooses to update.
4. The Android update dialog could crash on a device without a browser. Now it shows a message instead.
5. The `hidden` attribute was overridden by CSS (bell count, upload form). Fixed globally.
6. The download page showed other devices' installers too prominently. They're now in a collapsed section.
7. Deleting a release left its "new version" notification behind. Now removed with it.
8. The Windows installer build needed Wine (which crashes in this environment). It now uses electron-builder's
   built-in uninstaller extractor, so it builds on Linux, macOS or Windows.

## Consolidation and Android on-phone mode (2026-12-01)

| Check | How | Result |
|---|---|---|
| Python tests | `pytest`: 77 tests (the 3 Streamlit tests went with the dashboard; 1 new test for data exploration) | ✅ |
| Phone vs server | Kotlin unit tests: scores for 200 held-out students within 1e-9 of Python's, pass chances within 1e-12, what-if identical, validation rules identical | ✅ 4/4 |
| Release APK | `apksigner verify` (v2 signature), `zipalign -c`, `unzip -t` (not corrupted), `aapt2 dump badging`: `io.github.gagan2808.studentplatform` 2.0.0 (code 3), min Android 8.0, target 15, 1.6 MB | ✅ |
| On a device, **no network** (Android 11 emulator, airplane mode) | Fresh install → *Start on this phone* → dashboard → prediction 65.4 / C / 84% (same as the server) with what-if → history → *How it works* + *Explore the data* → profile edit → app fully closed and reopened (data kept) → app updated in place (data kept) → *Delete all my data* | ✅ |
| Release build on the device | Signed release APK: offline start, prediction, insights; no crashes in the log | ✅ |
| Lint, doctor | `ruff`; System Doctor 0 errors | ✅ |

## AI Brain add-on (2026-12-02)

Full details: [AI_BRAIN.md](AI_BRAIN.md#test-report).

| Check | How | Result |
|---|---|---|
| Existing features | The 77 existing tests, on SQLite and PostgreSQL; browser check of every student page and a prediction; header layout measured before and after | ✅ unchanged |
| AI Brain | 30 new tests (providers against protocol-level mocks of Ollama and the Claude API, fallback, memory, privacy, safety, limits) and 24 browser checks | ✅ |
| Start-up, doctor, Android build, fresh install | `restart.sh`, `health-check.sh`, System Doctor 0 errors, `assembleDebug` + unit tests, fresh virtual environment with `pip check` | ✅ |
| With a real language model | Not possible here (Ollama downloads blocked, no API key) | ⏳ needs your PC: install Ollama, `ollama pull llama3.2`, ask one question |

## Not tested here (needs your environment)

| Item | Why | What to do |
|---|---|---|
| **Installing the Windows `.exe` on a real Windows PC** | No Windows machine available; Wine crashes in this environment. The installer was built and inspected, and the app's code was tested on Linux. | Run the installer once: shortcut, start, login, uninstall via Settings → Apps |
| Windows auto-update end to end | Needs two installed versions on Windows | Publish 1.0.1 in Admin → Apps, then *Help → Check for updates* |
| Android on a physical phone / newer Android | Tested on an Android 11 emulator only | Install the APK on one real phone (Android 8+) |
| iPhone "Add to Home Screen" | No Apple device; Safari steps written from Apple's documented flow | Try it on one iPhone |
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
- The AI Brain's answers are only as good as the model you connect; small local models make more mistakes, especially in Hindi.
