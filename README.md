# EV Care Backend

FastAPI + PostgreSQL API for the EV Care mobile/web app.

- Authentication: Neon Auth (Managed Better Auth) — Neon-signed EdDSA JWTs for the web portal and opaque `evc_app_` app-session tokens for the Android app (Bearer)
- Database: PostgreSQL via `psycopg 3` connection pool
- Migrations: versioned SQL files in `backend/migrations/`, applied automatically on startup and by `init_db.py`

## Prerequisites

- Python 3.12+ (3.11+ should work)
- PostgreSQL 15+ **or** Docker Desktop
- A Neon project with Neon Auth enabled (email/password and Google providers configured in Neon Console)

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
| `NEON_AUTH_BASE_URL` | production branch auth URL | Neon Auth base URL for the branch/database, ending in `/auth` |
| `NEON_AUTH_JWKS_URL` | `<NEON_AUTH_BASE_URL>/.well-known/jwks.json` | Optional JWKS override for token verification |
| `NEON_AUTH_TRUSTED_ORIGIN` | `https://evcare-web.vercel.app` | Public web origin sent as `Origin` to Neon Auth (must be a trusted origin on the branch) and used for password-reset redirects |
| `APP_SESSION_TTL_DAYS` | `30` | Lifetime of native app-session tokens (`evc_app_...`) |
| `NATIVE_HANDOFF_TTL_SECONDS` | `120` | Lifetime of single-use Google-to-app handoff codes (`evc_ho_...`) |
| `EAS_ACCESS_TOKEN` | blank | Expo personal access token used by `GET /app/android/latest` to query EAS build status (read `EAS_ACCESS_TOKEN` from Vercel/secret store) |
| `EAS_PROJECT_ID` | `cae96096-7749-4e02-bffd-62b5c7eb6e00` | EAS project ID for the EV Care app |
| `EAS_BUILD_PROFILE` | `production` | EAS build profile filtered for Android releases |
| `EAS_GRAPHQL_URL` | `https://api.expo.dev/graphql` | Expo GraphQL endpoint |
| `GITHUB_REPO` | `Fahad840-dev/Frontend` | Repository where the release workflow publishes APK assets |
| `GITHUB_ANDROID_RELEASE_PREFIX` | `android-build-` | GitHub Release tag prefix (`android-build-<versionCode>`) |
| `GITHUB_ANDROID_ASSET_NAME` | `ev-care-owner.apk` | APK asset name in the GitHub Release |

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
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

   Bind to `0.0.0.0` (not `127.0.0.1`) so a physical phone on the same Wi-Fi can reach the API through the Development Client at `http://<PC-LAN-IP>:8000`.

5. Verify:

   - Health: http://127.0.0.1:8000/health -> `{"status":"healthy"}`
   - Swagger docs: http://127.0.0.1:8000/docs
   - Android release status: http://127.0.0.1:8000/app/android/latest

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

Tests use dependency overrides for auth and run against a **disposable** PostgreSQL database. Create it once:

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

All business routes require `Authorization: Bearer <token>`, where `<token>` is either a Neon Auth JWT (web staff portal) or an app-session token issued by `POST /auth/native/password` / `POST /auth/native/handoff/exchange` (Android owner app).

| Area | Routes |
| --- | --- |
| Auth | `GET /auth/me`, `POST /auth/sync` (body: `full_name`, `phone`, `role` = `ev_owner` \| `mechanic` \| `service_center` \| `partner`); native session: `POST /auth/native/password`, `POST /auth/native/refresh`, `POST /auth/native/sign-out`; Google-to-app bridge: `POST /auth/native/handoff`, `POST /auth/native/handoff/exchange`; passwords: `POST /auth/password/forgot`, `POST /auth/password/reset` |
| Garage | `GET/POST /vehicles`, `PATCH /vehicles/{id}/photo`, `DELETE /vehicles/{id}` |
| Issues | `GET/POST /issues`, `PATCH /issues/{id}/status`, `DELETE /issues/{id}` |
| Emergency | `GET/POST /emergency`, `PATCH /emergency/{id}/location`, `PATCH /emergency/{id}/status`, `DELETE /emergency/{id}` |
| Mechanic requests | `GET /mechanic-requests/mechanics`, `POST /mechanic-requests/`, `GET /mechanic-requests/mechanic/{id}`, `GET /mechanic-requests/owner/{id}`, `PATCH /mechanic-requests/{id}/decision`, `PATCH /mechanic-requests/{id}/status` |
| Partner matching | `POST /partner-matching/garage`, `PATCH /partner-matching/garage/availability`, `POST /partner-matching/issues/{id}/match`, `GET /partner-matching/dashboard`, `PATCH /partner-matching/requests/{id}/decision`, `PATCH /partner-matching/requests/{id}/status`, `PATCH /partner-matching/requests/{id}/location` |
| Android release | `GET /app/android/latest` (public; latest EAS production build status, APK download URL, and updater state) |
| Service | `GET /`, `GET /health` |

Roles are stored in `profiles.role`. Ownership checks prevent one user from reading/modifying another user's vehicles, issues, emergency requests, or mechanic/partner requests.

## Android Release Status & Download Page

`GET /app/android/latest` in `app/api/app_release.py` is public and never requires auth. It calls `app/services/eas_releases.py`, which queries the Expo GraphQL API (`EAS_ACCESS_TOKEN`) for recent builds of the `production` profile on project `cae96096-7749-4e02-bffd-62b5c7eb6e00`.

- Response `state` is `ready` (a finished release exists), `building` (latest build is queued/in progress), `no_release`, or `unavailable` (Expo cannot be reached or `EAS_ACCESS_TOKEN` is missing).
- `release` is the newest successfully finished build with an APK URL; `latest_build` is the most recent build of any status; `update_in_progress` is true while a new build is active.
- If the Frontend workflow has published a GitHub Release asset at `https://github.com/<GITHUB_REPO>/releases/download/android-build-<versionCode>/ev-care-owner.apk`, the service uses that durable link (verified with a HEAD request) and reports `download_source: "github"`; otherwise it falls back to Expo's artifact URL (`download_source: "expo"`, expires after roughly 14 days).
- Results are cached for 20 seconds (5 seconds when Expo is unavailable), so the public `/download` page can poll every 20 seconds without hammering Expo.

The Frontend workflow `.github/workflows/android-release.yml` builds a new production APK and publishes the GitHub Release on every push to `main`. The backend itself does not build APKs.

Legacy unauthenticated `/auth/register` and `/auth/login` endpoints were removed; Neon Auth is the only authentication system.

## Neon Auth Notes

- The API verifies Neon Auth JWTs locally with the branch JWKS (`NEON_AUTH_BASE_URL`, EdDSA, issuer/audience = auth host origin, 60s clock-skew leeway); no Neon API key is needed at runtime.
- Email/password sign-in and sign-up for the Android app are proxied through the backend to Neon Auth's REST API (`/sign-in/email`, `/sign-up/email`, `GET /token`); the backend then issues a long-lived opaque app-session token. The Neon session cookie is never returned to the app.
- Google sign-in in the Android app opens `<web-origin>/auth/native` in a browser session; the web page signs in with Neon Auth and asks the backend for a single-use `evc_ho_...` code, then returns to the app via `evcare://auth/native?code=...`, which the app exchanges for an app-session token.
- Neon Auth lives in the `neondb` database on the production branch; the current backend's own tables live in a separate `evcare` database on the same branch (see Deployment).
- Password reset emails are sent by Neon Auth. The reset link redirects to `<NEON_AUTH_TRUSTED_ORIGIN>/reset-password?token=...`; `NEON_AUTH_TRUSTED_ORIGIN` must be a trusted origin configured on the branch.
- Linking an existing local account by email is allowed when the Neon Auth email is verified or the existing account is already verified; otherwise the API returns `409` asking the user to verify first.
- For production Google sign-in and email deliverability, configure your own Google OAuth client and SMTP provider in Neon Console (the shared Neon Google credentials and shared SMTP sender are for development/testing).

## Deployment (Vercel + Neon)

The backend runs as a Vercel FastAPI function with a Neon PostgreSQL database.

- Live API: https://evcare-api.vercel.app (`/health`, `/docs`)
- Web app: https://evcare-web.vercel.app
- Database: Neon PostgreSQL, project `EV Care` (`jolly-water-90578985`), branch `production`:
  - `evcare` database: backend application tables (pooled connection; migrations run automatically)
  - `neondb` database: Neon Auth (`neon_auth` schema) — leave its legacy `public` tables untouched
- Auth host origin and backend CORS origin: `https://evcare-web.vercel.app`

Deploy from `backend/`:

```powershell
cd backend
vercel link --yes --project evcare-api
vercel env set "DATABASE_URL=<neon-pooled-evcare-db-url>" "CORS_ORIGINS=https://evcare-web.vercel.app" "NEON_AUTH_BASE_URL=https://ep-lingering-surf-bi4ycovi.neonauth.c-5.ap-southeast-1.aws.neon.tech/neondb/auth" "NEON_AUTH_TRUSTED_ORIGIN=https://evcare-web.vercel.app" "APP_ENV=production" "EAS_ACCESS_TOKEN=<expo-personal-access-token>" --environment production --force
vercel --prod --yes
```

`EAS_ACCESS_TOKEN` is a secret in Vercel Production (`evcare-api`); create it from https://expo.dev/settings/access-tokens with read access to EAS builds. The same Expo token is stored as the `EXPO_TOKEN` GitHub Actions secret in `Fahad840-dev/Frontend` for the release workflow. Use `vercel env add EAS_ACCESS_TOKEN production --force` (piping the token on stdin) so it is stored as a secret rather than a plain variable.

Notes:

- Use a Neon pooled connection string with `sslmode=require`.
- The app applies pending migrations automatically on startup.
- `CORS_ORIGINS` must contain the exact deployed web origin(s), comma-separated.
- After changing environment variables, redeploy with `vercel --prod --yes`.
- The root `Dockerfile` and `docker-compose.yml` remain for local development.

## Troubleshooting

- **`503 Authentication service unavailable`**: token verification could not fetch the Neon Auth JWKS or reach Neon Auth; check `NEON_AUTH_BASE_URL` and network/DNS, then retry.
- **`401 Invalid or expired authentication token`**: send a fresh Neon Auth JWT (web) or app-session token (Android), or sign in again.
- **`403 Active <role> account required`**: call `POST /auth/sync` with the correct `role` after signup, or update the user's profile role in the database.
- **CORS errors on web**: add the browser origin to `CORS_ORIGINS` (comma-separated) and restart the API.
- **`connection refused` / migration hangs**: ensure PostgreSQL is running and `DATABASE_URL` host/port are reachable; in Docker Compose the backend waits for the `postgres` healthcheck.
- **Migrations not applying**: check the `schema_migrations` table; each file in `backend/migrations/` is applied once in filename order.
