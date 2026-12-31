# Duvéra Campus Tracker

A private, single-owner CRM and 90-day marketing execution tracker for Duvéra's campus pre-launch campaign.

## What is included

- Contact CRM: add prospects with only a name, then fill in phone, department, level, role and other details later.
- Contact pipeline: Identified, Contacted, Interested, Engaged, Demo requested, Pilot prospect, Onboarded and Not interested.
- Separate milestones for meaningful conversations, explicit interest, Campus Network membership and pilot commitment.
- Contact activity notes and follow-up dates.
- Follow-up queue with overdue, due-today and upcoming groups.
- The complete January 1–March 31, 2027 daily checklist (90 tasks) with saved completion status.
- Dashboard metrics, CSV export and optional browser reminder while the app is open.
- Password-protected, single-owner login.
- SQLite for local use, with PostgreSQL support for hosted deployments.

## Stack

- Frontend: dependency-free HTML, CSS and JavaScript (no Node/npm install required)
- Backend: Python + FastAPI
- Local database: SQLite
- Hosted database: PostgreSQL (optional)

The browser app is intentionally dependency-free to keep the tracker simple to run and inexpensive to maintain. The frontend source is in `frontend/dist/`; the API is in `server/`.

## Run locally

Requirements: Python 3.11+.

1. Open a terminal in the project folder.
2. Create and activate a virtual environment:

   ```bash
   python -m venv .venv
   # macOS / Linux
   source .venv/bin/activate
   # Windows PowerShell
   .venv\\Scripts\\Activate.ps1
   ```

3. Install the backend dependencies:

   ```bash
   pip install -r requirements.txt
   ```

4. Create your local environment file:

   ```bash
   cp .env.example .env
   ```

   Open `.env` and replace `APP_PASSWORD` with a private password and `SESSION_SECRET` with a long random string. Do not commit `.env` to GitHub.

5. Start the app from the project root:

   ```bash
   uvicorn server.main:app --reload --port 8000
   ```

6. Open <http://localhost:8000> and sign in with the `APP_PASSWORD` from `.env`.

The first backend start creates the SQLite database at `server/data/duvera.db` and seeds the 90-day plan. Your records and completed tasks persist there between local restarts. No separate frontend server is required.

## Production / hosted deployment

For a low-cost or free-tier deployment, host the FastAPI app and its static frontend together, and use a managed PostgreSQL database. This project automatically uses PostgreSQL when `DATABASE_URL` starts with `postgres://` or `postgresql://`; otherwise it uses local SQLite.

If using PostgreSQL, install the optional driver:

```bash
pip install -r requirements.txt -r requirements-postgres.txt
```

Set these environment variables in the hosting dashboard:

- `APP_PASSWORD`: a strong, private workspace password.
- `SESSION_SECRET`: a long random secret (at least 32 random characters).
- `DATABASE_URL`: the provider's PostgreSQL connection string, including SSL settings where required.

Suggested Render-style build command:

```bash
pip install -r requirements.txt -r requirements-postgres.txt
```

Suggested start command:

```bash
uvicorn server.main:app --host 0.0.0.0 --port $PORT
```

**Important:** Do not use SQLite on a free hosting service with an ephemeral filesystem. Data can disappear when the service is redeployed or restarted. Use PostgreSQL for hosted use, or a hosting plan with a persistent disk. Confirm current free-tier limits, sleeping/pausing behaviour and database backup options before deployment; providers change these terms.

## Data and privacy

- This is a single-user workspace, not a public-facing class dues application.
- Do not store bank PINs, student passwords, payment card details or other sensitive credentials in notes.
- Use HTTPS in production. The session cookie is marked secure when the app is accessed over HTTPS.
- Back up the database regularly. Use the full JSON backup in Settings to include contacts, activity history and checklist completion; CSV export is for contacts only.
- The morning browser notification is shown only when the site is open in a supported browser. It is not a guaranteed alarm when the app is closed.

## Goal definitions used in the dashboard

- **50 class reps contacted:** 50 distinct class representatives personally reached. A name added to the prospect list does not count.
- **30 meaningful conversations:** 30 two-way conversations where the rep explains their current process, hears the relevant Duvéra explanation and can ask questions.
- **20 interested reps:** 20 reps who explicitly ask for more information, a demo or updates. The tracker counts the separate `Explicitly interested` milestone; setting a pipeline status to Interested or a later stage also records interest.
- **10 pilot classes:** 10 reps who have clearly indicated an intention to use Duvéra for an upcoming class collection, subject to product readiness. The tracker counts `Pilot class commitment` separately.
- **5 active ambassadors:** 5 people marked Active after agreeing to help and completing at least one activity. The tracker counts ambassador status separately; update it only after the activity has happened.
- **₦0 marketing spend:** target for paid advertising and paid marketing services, not a claim that hosting or connectivity can never cost money.

## Brand

`brand-palette-reference.png` is the supplied colour reference. The interface uses the mint, green and warm yellow palette. It currently uses a text wordmark because the supplied image contains colour swatches rather than standalone logo artwork.
