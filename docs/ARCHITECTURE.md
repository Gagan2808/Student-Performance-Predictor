# Architecture and security

```
 Browser (phone / laptop)
   │  HTTPS (in production, terminated by the host)
   ▼
 FastAPI app  ── student_platform.main ──────────────────────────────────┐
   ├─ static web app (HTML/CSS/JS, no build step, no third-party scripts) │
   ├─ /api/auth     register, login, logout, forgot/reset password        │
   ├─ /api/...      profile, predictions (private), dashboard, insights   │
   ├─ /api/admin    students, stats, health, doctor, logs, settings,      │
   │                backups, batch prediction       (administrators only) │
   ├─ middleware    CSRF check, security headers, request metrics, errors │
   └─ ml_service ──► student_performance (existing ML package, unchanged) │
   ▼                                                                       │
 SQLAlchemy ──► SQLite (local file)  or  PostgreSQL (production) ◄─────────┘
```

* **One process.** The API and the website are served together, so there's one thing to host and no
  cross-origin setup. Multiple students use it at the same time; each request is independent and all
  state is in the database.
* **One ML package (`src/student_performance`) for everything.** The website, the API, and the model exported
  into the Android app's on-phone mode all use the same feature definitions, valid ranges, models and metrics.
* **Environments.** `APP_ENV=development|production|test`. Local development uses SQLite and a `.env` file.
  Production uses PostgreSQL and the host's environment variables. They never share a database or secrets.

## Data model

| Table | Purpose |
|---|---|
| `users` | Account: email, name, school/class, **scrypt password hash**, role (`student`/`admin`), active flag, lockout counters |
| `sessions` | Login sessions. Only a keyed hash of the session token is stored. |
| `password_reset_tokens` | Single-use reset links (hashed, expire after 30 minutes) |
| `predictions` | A student's saved predictions: inputs, score, grade, pass probability. Belongs to one user. |
| `app_settings` | Admin-editable settings (registration open, announcement, account deletion) |
| `doctor_reports` | Saved System Doctor results |
| `audit_log` | Security events (login, failed login, lockout, account changes). No passwords or student data. |

## Security measures

| Threat | Protection |
|---|---|
| Stolen database | Passwords hashed with scrypt (memory-hard, random salt). Session and reset tokens stored only as HMAC hashes. |
| Password guessing | Per-IP and per-email rate limits; account locked for 15 minutes after 5 failures; password policy (8+ chars, letter + number, not the email, not common) |
| Account discovery | "Forgot password" gives the same answer whether or not the email exists; unknown emails take the same time to reject |
| Session theft | Random 256-bit tokens in an `HttpOnly`, `SameSite=Lax` cookie; in production also `Secure` and `__Host-` (HTTPS only, locked to the exact host); sessions expire; logout, password change/reset and deactivation revoke sessions on the server |
| Cross-site request forgery | Every state-changing API call must carry a custom header (which other sites can't send) and a matching `Origin` |
| Cross-site scripting | The web app inserts all user data as text (never HTML); strict Content-Security-Policy with no inline scripts or styles; input validation rejects `<` `>` in names |
| Clickjacking / sniffing | `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy`, HSTS in production |
| One student reading another's data | Every prediction query filters by the logged-in user's id; someone else's id returns **404** (not 403), so ids can't be probed. Covered by tests. |
| Students using admin functions | Every `/api/admin` route requires the admin role (403 otherwise); the admin menu isn't shown to students. Covered by tests. |
| Admins seeing private data | The admin student list shows counts and account information, not students' prediction inputs or results |
| Leaked secrets | No secrets in code; `.env` is git-ignored; production refuses to start without a strong `SECRET_KEY`; API docs are hidden in production |
| Bad input | Pydantic validation with ranges and allowed values on every field; friendly 422 messages; upload size limits |
| Path traversal | Backup downloads only accept names matching `backup-YYYYMMDD-HHMMSS.db/sql` |

## Logging and monitoring

* `logs/app.log`: rotating file (2 MB × 5) and console. Warnings, errors with tracebacks and slow
  requests (> 1 s). Each error response carries a reference id that also appears in the log.
* Admin → System: uptime, request count, error count, median and 95th-percentile response time,
  database/model status, and the System Doctor.
* Admin → Logs: error log viewer and security-event (audit) log.
* `/api/health`: public liveness check (database + model) used by Docker and the hosting platform.

## Known design limits

* **Rate limits are kept in memory per server process.** That's fine for one server process (the default). If you
  run several workers or instances, the limits apply per process; use a shared store such as Redis at that scale.
* **Schema changes use `create_all`**, which creates missing tables but doesn't alter existing ones. Add Alembic
  migrations before changing existing columns in a live database.
* **The "doctor" is rule-based**, not an AI model. Each rule runs a real test and knows its explanation and
  repair. That makes it predictable and safe to run on its own.
