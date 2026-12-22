# EV Care Backend

FastAPI + PostgreSQL API for the EV Care mobile/web app.

- Authentication: Firebase ID tokens (Bearer)
- Database: PostgreSQL via `psycopg 3` connection pool
- Migrations: versioned SQL files in `backend/migrations/`, applied automatically on startup and by `init_db.py`

## Prerequisites

- Python 3.12+ (3.11+ should work)
- PostgreSQL 15+ **or** Docker Desktop
- A Firebase project with Email/Password sign-in enabled (default project: `evca-adce8`)

## Repository Layout

```
Backend/
  Dockerfile
  docker-compose.yml
  backend/
    app/                 # FastAPI app (api/, core/)
    migrations/          # 001_initial_schema.sql, ...
    tests/               # pytest integration tests
    init_db.py           # runs pending migrations
    requirements.txt
    requirements-dev.txt
    .env.example
```

## Environment Variables

Copy the example file and adjust if needed:

```powershell
cd backend
Copy-Item .env.example .env
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `development` | Runtime environment label |
| `DATABASE_URL` | `postgresql://evcare:evcare@localhost:5432/evcare` | PostgreSQL connection string (Neon/Supabase/RDS URLs work too; use `sslmode=require` when required by the host) |
| `DB_POOL_MIN_SIZE` / `DB_POOL_MAX_SIZE` | `1` / `10` | Connection pool sizing |
| `CORS_ORIGINS` | localhost Expo/web origins | Comma-separated or JSON list of allowed browser origins. Add your deployed web URL in production. |
| `FIREBASE_PROJECT_ID` | `evca-adce8` | Firebase project whose ID tokens are accepted |
| `FIREBASE_CHECK_REVOKED` | `false` | Set `true` to check revoked tokens via Firebase Admin API (requires Google credentials) |

Never commit `.env` or service-account JSON files.

## Run Locally (without Docker)

1. Start PostgreSQL and create a database/user (defaults used below):

   ```sql
   CREATE USER evcare WITH PASSWORD 'evcare';
   CREATE DATABASE evcare OWNER evcare;
   ```

2. Create a virtual environment and install dependencies:

   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. Run migrations (optional — the API also applies them on startup):

   ```powershell
   python init_db.py
   ```

4. Start the API:

   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

5. Verify:

   - Health: http://127.0.0.1:8000/health -> `{"status":"healthy"}`
   - Swagger docs: http://127.0.0.1:8000/docs

## Run with Docker (Backend + PostgreSQL)

From the `Backend/` directory:

```powershell
docker compose up --build
```

This starts:

- `postgres` on `localhost:5432` (database `evcare`, user `evcare`, password `evcare`, persistent volume `evcare_pgdata`)
- `backend` on `localhost:8000`; the container runs `python init_db.py` before starting uvicorn and serves on `$PORT` (default `8000`)

Stop everything:

```powershell
docker compose down
```

To wipe the local database volume as well: `docker compose down -v`.

## Tests

Tests use dependency overrides for Firebase auth and run against a **disposable** PostgreSQL database. Create it once:

```powershell
docker compose up -d postgres
docker exec -it evcare-postgres psql -U evcare -d evcare -c "CREATE DATABASE evcare_pytest;"
```

Then:

```powershell
cd backend
pip install -r requirements-dev.txt
python -m pytest -q
```

Override the test database with `TEST_DATABASE_URL` if needed. Tests truncate all application tables between cases, so never point them at data you care about.

## API Overview

All business routes require `Authorization: Bearer <firebase-id-token>`.

| Area | Routes |
| --- | --- |
| Auth | `GET /auth/me`, `POST /auth/sync` (body: `full_name`, `phone`, `role` = `ev_owner` \| `mechanic` \| `service_center` \| `partner`) |
| Garage | `GET/POST /vehicles`, `PATCH /vehicles/{id}/photo`, `DELETE /vehicles/{id}` |
| Issues | `GET/POST /issues`, `PATCH /issues/{id}/status`, `DELETE /issues/{id}` |
| Emergency | `GET/POST /emergency`, `PATCH /emergency/{id}/location`, `PATCH /emergency/{id}/status`, `DELETE /emergency/{id}` |
| Mechanic requests | `GET /mechanic-requests/mechanics`, `POST /mechanic-requests/`, `GET /mechanic-requests/mechanic/{id}`, `GET /mechanic-requests/owner/{id}`, `PATCH /mechanic-requests/{id}/decision`, `PATCH /mechanic-requests/{id}/status` |
| Partner matching | `POST /partner-matching/garage`, `PATCH /partner-matching/garage/availability`, `POST /partner-matching/issues/{id}/match`, `GET /partner-matching/dashboard`, `PATCH /partner-matching/requests/{id}/decision`, `PATCH /partner-matching/requests/{id}/status`, `PATCH /partner-matching/requests/{id}/location` |
| Service | `GET /`, `GET /health` |

Roles are stored in `profiles.role`. Ownership checks prevent one user from reading/modifying another user's vehicles, issues, emergency requests, or mechanic/partner requests.

Legacy unauthenticated `/auth/register` and `/auth/login` endpoints were removed; Firebase is the only authentication system.

## Firebase Setup Notes

- The API verifies Firebase ID tokens locally with Google's public keys using `FIREBASE_PROJECT_ID`; no service-account file is needed when `FIREBASE_CHECK_REVOKED=false`.
- If you enable `FIREBASE_CHECK_REVOKED=true`, provide Google Application Default Credentials (`GOOGLE_APPLICATION_CREDENTIALS`).
- Enable the **Email/Password** provider in Firebase Console -> Authentication -> Sign-in method.
- Add your deployed web domain to Firebase Console -> Authentication -> Settings -> Authorized domains so browser sign-in works.
- The app can send a verification email on signup; linking a pre-existing account with the same email requires a verified Firebase email, otherwise the API returns `409` asking the user to verify first.

## Deployment (Vercel + Neon)

The backend runs as a Vercel FastAPI function with a Neon PostgreSQL database.

- Live API: https://evcare-api.vercel.app (`/health`, `/docs`)
- Web app: https://evcare-web.vercel.app
- Database: Neon PostgreSQL (pooled connection; migrations run automatically)
- Firebase authorized domain and backend CORS origin: `https://evcare-web.vercel.app`

Deploy from `backend/`:

```powershell
cd backend
vercel link --yes --project evcare-api
vercel env set "DATABASE_URL=<neon-pooled-url>" "CORS_ORIGINS=https://evcare-web.vercel.app" "FIREBASE_PROJECT_ID=evca-adce8" "APP_ENV=production" --environment production --force
vercel --prod --yes
```

Notes:

- Use a Neon pooled connection string with `sslmode=require`.
- The app applies pending migrations automatically on startup.
- `CORS_ORIGINS` must contain the exact deployed web origin(s), comma-separated.
- After changing environment variables, redeploy with `vercel --prod --yes`.
- The root `Dockerfile` and `docker-compose.yml` remain for local development.

## Troubleshooting

- **`503 Authentication service unavailable`**: token verification could not reach Google's public keys; check network/DNS and retry.
- **`401 Invalid or expired authentication token`**: send a fresh Firebase ID token from the client.
- **`403 Active <role> account required`**: call `POST /auth/sync` with the correct `role` after signup, or update the user's profile role in the database.
- **CORS errors on web**: add the browser origin to `CORS_ORIGINS` (comma-separated) and restart the API.
- **`connection refused` / migration hangs**: ensure PostgreSQL is running and `DATABASE_URL` host/port are reachable; in Docker Compose the backend waits for the `postgres` healthcheck.
- **Migrations not applying**: check the `schema_migrations` table; each file in `backend/migrations/` is applied once in filename order.
