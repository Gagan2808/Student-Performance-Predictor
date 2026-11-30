"""Start / stop / restart / status for the local server (used by start.bat, stop.bat, ...).

Fixes the usual command-prompt problems in one place:
* always works from the project folder, whatever directory the prompt was opened in
* checks Python version and required packages, with a clear message if setup is needed
* creates .env on first run
* if the port is taken by another program, picks the next free port automatically
* runs the server in the background, waits until it is really healthy, opens the browser
* stop works by process id, with no need to find the window
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
RUN_DIR = ROOT_DIR / "run"
STATE_FILE = RUN_DIR / "server.json"
SERVER_LOG = ROOT_DIR / "logs" / "server.out"
REQUIRED_MODULES = ["fastapi", "uvicorn", "sqlalchemy", "pandas", "sklearn", "email_validator", "python_multipart"]
IS_WINDOWS = os.name == "nt"


def say(msg: str) -> None:
    print(msg, flush=True)


# ---- state & probes ----------------------------------------------------------------------
def read_state() -> dict | None:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_state(state: dict) -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def clear_state() -> None:
    STATE_FILE.unlink(missing_ok=True)


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def health(url: str, timeout: float = 2.0) -> dict | None:
    """Return the platform's health JSON if *our* server answers at url, else None."""
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout) as resp:  # noqa: S310 (local URL)
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # 503 still means our server is up but unhealthy
        try:
            data = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            return None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and "version" in data else None


def port_free(host: str, port: int) -> bool:
    bind_host = "0.0.0.0" if host in ("0.0.0.0", "") else "127.0.0.1"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if not IS_WINDOWS:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((bind_host, port))
        except OSError:
            return False
    return True


def find_free_port(host: str, start: int, attempts: int = 20) -> int | None:
    for port in range(start, start + attempts):
        if port_free(host, port):
            return port
    return None


def running_server() -> dict | None:
    state = read_state()
    if not state:
        return None
    if pid_alive(state.get("pid", -1)) and health(state["url"]):
        return state
    return None


# ---- pre-flight --------------------------------------------------------------------------
def preflight() -> list[str]:
    problems = []
    if sys.version_info < (3, 10):  # noqa: UP036 - clear message for users on old Python
        problems.append(f"Python 3.10 or newer is required (this is {sys.version.split()[0]}).")
    missing = []
    for mod in REQUIRED_MODULES:
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        problems.append(
            "Missing packages: " + ", ".join(missing) + ". Run setup.bat (Windows) or ./setup.sh to install them."
        )
    if not (ROOT_DIR / "src" / "student_platform" / "main.py").exists():
        problems.append("Project files are incomplete (src/student_platform missing). Download the project again.")
    return problems


# ---- commands ----------------------------------------------------------------------------
def start(open_browser: bool = True, wait_seconds: int = 180) -> int:
    os.chdir(ROOT_DIR)
    problems = preflight()
    if problems:
        for p in problems:
            say(f"[ERROR] {p}")
        return 1

    sys.path.insert(0, str(ROOT_DIR / "src"))
    from student_platform.cli import ensure_env_file
    from student_platform.settings import get_settings

    if ensure_env_file():
        say("[FIXED] Created .env with a new random SECRET_KEY.")
    settings = get_settings()

    existing = running_server()
    if existing:
        say(f"Student Platform is already running: {existing['url']}")
        if open_browser:
            webbrowser.open(existing["url"])
        return 0
    if read_state():
        clear_state()  # stale file from a crash or reboot

    port = settings.port
    if not port_free(settings.host, port):
        new_port = find_free_port(settings.host, port + 1)
        if new_port is None:
            say(f"[ERROR] Port {port} and the next 20 ports are busy. Close other programs or set PORT in .env.")
            return 1
        say(f"[FIXED] Port {port} is used by another program - using port {new_port} instead.")
        port = new_port

    browse_host = "127.0.0.1" if settings.host in ("0.0.0.0", "") else settings.host
    url = f"http://{browse_host}:{port}"
    SERVER_LOG.parent.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT_DIR / "src"), os.environ.get("PYTHONPATH")])),
    }
    if port != settings.port:
        env["PORT"] = str(port)
        env.setdefault("PUBLIC_BASE_URL", url)
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "student_platform.main:app",
        "--host",
        settings.host,
        "--port",
        str(port),
        "--proxy-headers",
    ]
    kwargs: dict = {"cwd": ROOT_DIR, "env": env, "stdin": subprocess.DEVNULL}
    if IS_WINDOWS:
        kwargs["creationflags"] = (
            subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
        )
    else:
        kwargs["start_new_session"] = True

    say(f"Starting Student Platform on {url} ...")
    with open(SERVER_LOG, "ab") as out:
        proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, **kwargs)
    write_state({"pid": proc.pid, "url": url, "port": port, "started": time.time()})

    deadline = time.time() + wait_seconds
    first_notice = True
    while time.time() < deadline:
        if proc.poll() is not None:
            clear_state()
            say(f"[ERROR] The server stopped while starting (exit code {proc.returncode}).")
            say(f"        Last lines of {SERVER_LOG.relative_to(ROOT_DIR)}:")
            for line in SERVER_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]:
                say("        " + line)
            say("        Run health-check.bat to diagnose.")
            return 1
        status = health(url)
        if status and status.get("status") == "ok":
            say(f"[HEALTHY] Student Platform is running: {url}")
            say("          Stop it with stop.bat (or: python -m student_platform.launcher stop)")
            if open_browser:
                webbrowser.open(url)
            return 0
        if first_notice and time.time() > deadline - wait_seconds + 8:
            say("          First start can take ~30 s while the prediction model is trained...")
            first_notice = False
        time.sleep(1)
    say(f"[ERROR] The server did not become healthy within {wait_seconds} s. See {SERVER_LOG}.")
    return 1


def stop() -> int:
    os.chdir(ROOT_DIR)
    state = read_state()
    if not state or not pid_alive(state.get("pid", -1)):
        clear_state()
        say("Student Platform is not running.")
        return 0
    pid = state["pid"]
    say(f"Stopping Student Platform (process {pid}) ...")
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        for _ in range(50):
            if not pid_alive(pid):
                break
            time.sleep(0.2)
        else:
            os.killpg(pid, signal.SIGKILL)
    for _ in range(50):
        if not pid_alive(pid):
            break
        time.sleep(0.2)
    if pid_alive(pid):
        say(f"[ERROR] Could not stop process {pid}. Close it from Task Manager.")
        return 1
    clear_state()
    say("[HEALTHY] Stopped.")
    return 0


def status() -> int:
    state = running_server()
    if state:
        info = health(state["url"]) or {}
        say(
            f"[HEALTHY] Running at {state['url']} (process {state['pid']}, database {info.get('database')}, "
            f"model {info.get('model')})"
        )
        return 0
    say("[WARNING] Student Platform is not running. Start it with start.bat.")
    return 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m student_platform.launcher")
    parser.add_argument("command", choices=["start", "stop", "restart", "status"])
    parser.add_argument("--no-browser", action="store_true", help="don't open the web browser")
    args = parser.parse_args(argv)
    if args.command == "start":
        return start(open_browser=not args.no_browser)
    if args.command == "stop":
        return stop()
    if args.command == "restart":
        stop()
        return start(open_browser=not args.no_browser)
    return status()


if __name__ == "__main__":
    raise SystemExit(main())
