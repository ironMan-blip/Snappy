#!/bin/sh
# One command to run Snappy: sets up .venv on first run, then starts the server.
set -e
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "First run: installing (one time)..."
  python3 -m venv .venv
  .venv/bin/pip install -q -r backend/requirements.txt
fi

# Tablet and small-phone tests need Lighthouse (Node); phone and computer tests work without it.
if [ ! -x node_modules/.bin/lighthouse ]; then
  if command -v npm >/dev/null 2>&1; then
    echo "Installing Lighthouse for tablet tests (one time)..."
    npm install --omit=dev --silent || echo "Warning: npm install failed. Tablet and small-phone tests will not work."
  else
    echo "Note: install Node.js (https://nodejs.org) for tablet and small-phone tests."
  fi
fi

if [ ! -f .env ] && [ -z "$GOOGLE_API_KEY" ]; then
  echo "Warning: no .env file with GOOGLE_API_KEY=... (see README.txt, step 1). Google may refuse tests."
fi

echo "Snappy running at http://localhost:${PORT:-8000} (Ctrl+C to stop)"
exec .venv/bin/python backend/app.py
