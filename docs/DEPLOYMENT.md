# Deployment guide: putting the platform online

Once deployed, students only need a web browser: no Python, CMD or installation, and your laptop can
be switched off. The platform runs on a hosting provider with a managed PostgreSQL database and HTTPS.

> **Status:** the project is deploy-ready. The Docker image was built and run in production mode against
> PostgreSQL during testing. It is **not deployed yet**: that needs your own hosting account (steps below).

## What you need

| Item | Why | Cost |
|---|---|---|
| A hosting account (Render recommended below; any Docker host works) | Runs the website and database | Free tiers exist with limits; check the provider's current pricing |
| An email account that can send via SMTP | Password-reset emails | Free options exist (e.g. a Gmail account with an app password) |
| Optional: a domain name | A short address like `students.yourschool.org` | About the price of a domain per year |

## Option A: Render (recommended, about 10 minutes)

The repository includes `render.yaml`, which creates the web service **and** the PostgreSQL database together,
generates a random `SECRET_KEY`, and connects the database automatically.

1. Make sure the code is on GitHub (branch `main`).
2. Sign in at <https://render.com> with your GitHub account.
3. **New → Blueprint**, choose the `Student-Performance-Predictor` repository, then **Apply**.
4. Render asks for the values marked `sync: false`:
   - `PUBLIC_BASE_URL`: you get the address after the first deploy (e.g. `https://student-platform.onrender.com`).
     Put a placeholder like `https://example.com` first, then come back and set the real address (step 6).
   - `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD`: your first administrator. The password needs at least
     8 characters with a letter and a number, and must not contain the email name.
   - `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`: see "Email" below. You can leave them empty
     at first; everything except password-reset emails works without them.
5. Wait for the deploy to finish (the first build takes a few minutes; it trains the model into the image).
6. Copy the service's `https://...onrender.com` address into `PUBLIC_BASE_URL` (Environment tab) and save.
7. Open the address, log in with the initial admin, then **delete `INITIAL_ADMIN_PASSWORD`** from the
   Environment tab. It's only used once, but it shouldn't stay stored.
8. Admin → System → **Run check**: the System Doctor tests the live deployment. Fix any ERROR it reports.

Every push to `main` then redeploys automatically (`autoDeploy: true`).

**Free-tier notes (check Render's current docs):** free web services sleep when nobody uses them, so the
first visit after a quiet period is slow. Free databases have size and lifetime limits. For a school relying
on it daily, use a paid instance and database.

## Option B: any Docker host (Railway, Fly.io, a VPS, ...)

```bash
docker build -t student-platform .
docker run -d --name student-platform -p 8000:8000 \
  -e APP_ENV=production \
  -e SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" \
  -e DATABASE_URL="postgresql://USER:PASSWORD@HOST:5432/DBNAME" \
  -e PUBLIC_BASE_URL="https://students.yourschool.org" \
  -e INITIAL_ADMIN_EMAIL="you@yourschool.org" -e INITIAL_ADMIN_PASSWORD="choose-a-strong-one-2026" \
  student-platform
```

Put an HTTPS reverse proxy (Caddy, nginx, or the platform's built-in one) in front of port 8000.
Production uses secure cookies, so **the site only works over HTTPS**.

## Required environment variables (production)

| Variable | Required | Example / notes |
|---|---|---|
| `APP_ENV` | yes | `production` |
| `SECRET_KEY` | yes | 48+ random characters. The app refuses to start without a strong one. |
| `DATABASE_URL` | yes | `postgresql://user:pass@host:5432/db` (`postgres://` is accepted too) |
| `PUBLIC_BASE_URL` | yes | `https://students.yourschool.org`, used in reset emails |
| `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` | first deploy | Creates the first admin once; remove the password afterwards |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | for password reset | e.g. `smtp.gmail.com`, `587` |
| `SESSION_HOURS` | no | Login duration, default 12 |
| `RELEASES_DIR` | no | Where uploaded app installers are stored (default `instance/releases`). Use a persistent disk, or publish releases as links to GitHub Releases. |
| `WEB_CONCURRENCY` | no | Server processes, default 1 (see the rate-limit note in ARCHITECTURE.md) |

Never commit these values. Set them in the host's environment or secrets settings.

## Email (password reset)

Any SMTP service works. With Gmail: turn on 2-step verification, create an **App password**, then set
`SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER=<the gmail address>`, `SMTP_PASSWORD=<app password>`,
`SMTP_FROM=<the gmail address>`. For larger schools, use a transactional email service (Brevo, Mailgun,
SendGrid, Amazon SES and similar), which all provide SMTP settings.

## Custom domain and HTTPS

1. In the host's dashboard (Render: Settings → Custom Domains), add `students.yourschool.org`.
2. At your domain registrar, create the DNS record the host shows you (usually a `CNAME` to the host's address).
3. The host issues a free HTTPS certificate automatically once DNS works.
4. Update `PUBLIC_BASE_URL` to the new address.

## Backups

* **PostgreSQL on a managed host:** use the provider's automatic backups. Check what your plan includes; paid
  plans usually include daily backups with restore.
* **Manual backup from your own computer** (needs PostgreSQL's `pg_dump`; use the database's *external* URL):
  `pg_dump --no-owner "postgresql://..." > backup-2026-12-01.sql`
* **Admin → System → Create backup now** works on servers that have `pg_dump` (the Docker image includes it).
  On SQLite (local installs) it always works.
* Restore: `psql "postgresql://..." < backup-2026-12-01.sql` into an empty database.

## Keeping development and production separate

| | Local development | Production |
|---|---|---|
| Configuration | `.env` file | Host environment variables |
| Database | `instance/platform.db` (SQLite) | Managed PostgreSQL |
| Cookies | HTTP allowed | HTTPS-only (`Secure`, `__Host-`) |
| Email | Written to `logs/outbox.log` | Sent by SMTP |
| API docs | `/api/docs` | Disabled |

For a test ("staging") site, create a second Render service from the `dev` branch with its own database.

## Apps

The Android and Windows apps, and the installable web app, all connect to this deployment. Once the site runs on
HTTPS, build the apps with your address built in (`STUDENT_PLATFORM_URL` for Android, `app-config.json` for
Windows) or let students type it on first start, then publish them in **Admin → Apps**. See [APPS.md](APPS.md).

## After deploying: checklist

- [ ] The site opens over `https://`, and you can register a test student and make a prediction
- [ ] Admin login works; `INITIAL_ADMIN_PASSWORD` is removed from the environment
- [ ] Admin → System → Run check shows no ERROR
- [ ] "Forgot password" email arrives (if SMTP is configured)
- [ ] Database backups are enabled on your plan
- [ ] Apps published in Admin → Apps, and the download page shows them (or links to GitHub Releases if your disk isn't persistent)
