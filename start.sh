#!/bin/sh
set -eu
cd "$(dirname "$0")"
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
api=$!
trap 'kill "$api" 2>/dev/null || true' EXIT
cd frontend
npm start -- -H 127.0.0.1
