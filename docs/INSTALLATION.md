# Installation and startup guide (your own computer)

This runs the platform on your computer, for development or a classroom on one Wi-Fi network.
To make it available to every student over the internet, see [DEPLOYMENT.md](DEPLOYMENT.md).

## Windows: one-click

1. **Install Python 3.12** from <https://www.python.org/downloads/>. On the first installer screen,
   tick **"Add python.exe to PATH"**.
2. **Download the project**: on GitHub, click **Code → Download ZIP** and extract it, for example to
   `D:\Student-Platform`. Extract it as it is; don't move or copy individual files out of it.
3. Double-click **`setup.bat`** (first time only, takes a few minutes). It:
   - creates a private Python environment in `.venv`
   - installs all packages
   - creates `.env` with a random secret key
   - creates the database and trains the prediction model
   - asks you to create the **administrator account**
4. Double-click **`start.bat`**. The browser opens at <http://127.0.0.1:8000>.

| Script | What it does |
|---|---|
| `setup.bat` | First-time installation (safe to run again; it skips what's already done) |
| `start.bat` | Starts the platform in the background and opens the browser. If setup hasn't run yet, it runs it first. |
| `stop.bat` | Stops the platform |
| `restart.bat` | Stop + start (use after changing `.env`) |
| `health-check.bat` | Runs the **Student System Doctor**: checks everything, repairs safe problems, asks before risky ones |

You can close the black CMD window after starting; the platform keeps running until `stop.bat`.

## Linux / macOS

```bash
./setup.sh      # first time
./start.sh      # start (add --no-browser on a server)
./stop.sh
./health-check.sh
```

## Manual commands (any OS)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pip install -e . --no-deps
python -m student_platform.cli init           # .env, database, model
python -m student_platform.cli create-admin   # administrator account
python -m student_platform.launcher start     # or: uvicorn student_platform.main:app
```

## Management commands

```bash
python -m student_platform.cli create-admin    # create or promote an administrator
python -m student_platform.cli backup          # database backup into backups/
python -m student_platform.cli cleanup         # remove expired sessions and reset links
python -m student_platform.launcher status     # is it running?
python -m student_platform.doctor --fix        # same as health-check.bat
python train.py                                # retrain the model after changing the data
```

## Other devices on the same Wi-Fi

Set `HOST=0.0.0.0` in `.env`, run `restart.bat`, and open `http://<your-computer's-IP>:8000` on the
phone. Windows Firewall will ask once whether to allow Python. Your computer must stay on for this to work;
for access from anywhere, deploy it (see [DEPLOYMENT.md](DEPLOYMENT.md)).

## Data exploration

The analysis from the earlier Streamlit dashboard (each factor against the final score, correlations, score
distribution, prediction errors, data quality) is now part of the platform: **How it works → Explore the data**.

## Troubleshooting

Run **`health-check.bat`** first. It explains every problem in plain language and fixes what it safely can.

| Message | Cause | Fix |
|---|---|---|
| `'python' is not recognized` | Python not installed or not on PATH | Reinstall Python and tick "Add python.exe to PATH" |
| `ImportError: attempted relative import with no known parent package` | `train.py` was replaced by the file from `src/student_performance/` | `health-check.bat` restores it (keeps a `.bak` copy), or download the project again |
| `[FIXED] Port 8000 is used by another program - using port 8001` | Another program uses the port | Nothing to do; it's handled. To make it permanent, set `PORT=8001` in `.env` |
| `Missing packages: ...` | Setup didn't finish | Run `setup.bat` again (needs internet) |
| `Setup did not finish` during pip install | No internet, proxy or antivirus | Check the connection, then run `setup.bat` again |
| Forgot the admin password | | `.venv\Scripts\python -m student_platform.cli create-admin` with a new email, or use "Forgot password?" |
| Need to see what went wrong | | `logs\server.out` (startup), `logs\app.log` (application), or Admin → System → Logs |

In development, password-reset emails are not sent. They're written to `logs/outbox.log` so you can
copy the link. Configure `SMTP_*` in `.env` to send real emails.
