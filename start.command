#!/bin/bash
# ZoneScope for macOS: double-click to start. Close this window (or press Ctrl+C) to stop.
cd "$(dirname "$0")" || exit 1

pause() { read -n 1 -s -r -p "Press any key to close."; echo; }

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "ZoneScope needs Python 3.10 or newer."
  echo "Install it from https://www.python.org/downloads/ and double-click start.command again."
  pause; exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "First run: installing ZoneScope's packages. This takes about a minute."
  if ! python3 -m venv .venv || ! .venv/bin/python -m pip install -q --upgrade pip \
     || ! .venv/bin/python -m pip install -q -r requirements.txt; then
    rm -rf .venv
    echo "Setup failed. Check your internet connection and try again."
    pause; exit 1
  fi
fi

PORT=$(grep -E '^PORT=' .env 2>/dev/null | head -1 | cut -d= -f2 | tr -d ' ')
( sleep 2; open "http://127.0.0.1:${PORT:-8010}" ) &
exec .venv/bin/python -m app
