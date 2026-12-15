#!/usr/bin/env bash
# One-click launcher for macOS/Linux: creates .venv on first run, installs/updates dependencies
# when requirements.txt changes, then starts the web UI at http://127.0.0.1:5000.
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
if [ ! -x ".venv/bin/python" ]; then
    echo "Creating virtual environment..."
    "$PY" -m venv .venv
fi
if ! cmp -s requirements.txt .venv/requirements.installed; then
    echo "Installing dependencies..."
    .venv/bin/python -m pip install --upgrade pip >/dev/null
    .venv/bin/python -m pip install -r requirements.txt
    cp requirements.txt .venv/requirements.installed
fi
exec .venv/bin/python app.py "$@"
