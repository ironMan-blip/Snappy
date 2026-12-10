#!/bin/sh
# One command to run Snappy: sets up .venv on first run, then starts the server.
set -e
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "First run: installing (one time)..."
  python3 -m venv .venv
  .venv/bin/pip install -q -r backend/requirements.txt
fi

if [ ! -f .env ] && [ -z "$GOOGLE_API_KEY" ]; then
  echo "Warning: no .env file with GOOGLE_API_KEY=... (see README.txt, step 1). Google may refuse tests."
fi

echo "Snappy running at http://localhost:${PORT:-8000} (Ctrl+C to stop)"
exec .venv/bin/python backend/app.py
