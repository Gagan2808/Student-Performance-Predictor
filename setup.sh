#!/usr/bin/env bash
# Student Platform - one-time setup (Linux/macOS).
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
"$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "[ERROR] Python 3.10+ is required."; exit 1; }
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip -q
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install -e . --no-deps -q
.venv/bin/python -m student_platform.cli init
.venv/bin/python -m student_platform.cli ensure-admin
echo "[HEALTHY] Setup complete. Run ./start.sh"
