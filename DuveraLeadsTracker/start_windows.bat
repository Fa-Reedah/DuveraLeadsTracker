@echo off
if not exist .venv (
  python -m venv .venv
)
call .venv\Scripts\activate
if not exist .env (
  copy .env.example .env >nul
  echo Created .env. Open it and set your own APP_PASSWORD and SESSION_SECRET, then run this file again.
  pause
  exit /b 1
)
pip install -r requirements.txt
uvicorn server.main:app --host 127.0.0.1 --port 8000
