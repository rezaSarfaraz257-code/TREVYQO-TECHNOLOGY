# Local Development

## Prerequisites

- Python 3.12+
- Node.js 22 LTS
- npm
- PostgreSQL for production-like local development (SQLite is used by default for a quick local boot)

## Backend

```powershell
cd Backend
$env:DJANGO_DEBUG = "true" # Local development only; set false in production
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Health check: `http://127.0.0.1:8000/api/v1/health/`

For production-like local settings, set `DATABASE_URL`, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=false`, and `DJANGO_ALLOWED_HOSTS` using environment variables. Never use the example secret in production.

## Frontend

```powershell
cd Frontend
npm install
npm run dev
```

The frontend dev server runs on `http://localhost:5173`.

## Before opening a pull request

Run backend checks and tests, then frontend typecheck, lint, and production build. Do not report a check as passing unless it was actually executed.
