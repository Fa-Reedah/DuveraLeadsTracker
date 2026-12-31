#!/usr/bin/env bash
set -e
if [ ! -d .venv ]; then python3 -m venv .venv; fi
source .venv/bin/activate
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env. Set APP_PASSWORD and SESSION_SECRET, then run this script again."
  exit 1
fi
pip install -r requirements.txt
uvicorn server.main:app --host 127.0.0.1 --port 8000
