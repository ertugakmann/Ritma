# Ritma

Personal fitness and workout-consistency tracker. Mobile-first, dark by default, PWA-ready.

**Status: Phase 2** — the frontend (Phase 1) still runs on mock data; the backend foundation (FastAPI + PostgreSQL + Alembic) is in place with health endpoints only. No authentication, models or business logic yet, and the frontend does not call the API yet.

## Frontend

### Scripts

- `npm run dev` — start the dev server
- `npm run typecheck` — generate route types, then run `tsc`
- `npm run lint` — ESLint
- `npm run build` / `npm start` — production build and server

### Notes

- Design tokens live in `src/app/globals.css` (`@theme`).
- Mock data is isolated in `src/lib/mock/`.
- Planned training (`types/programme.ts`) and completed training (`types/session.ts`) are deliberately separate.
- The frontend will talk to the FastAPI backend over REST in a later phase; no API client exists yet. Only FastAPI accesses PostgreSQL.
- Mock data (`buildMockDashboard`) is generated relative to the current date and is clearly labelled in the UI.

## Backend (`backend/`)

FastAPI, Pydantic 2, synchronous SQLAlchemy 2.0, Alembic and PostgreSQL. Python 3.12–3.14 (developed on 3.13).

### Prerequisites

- Python 3.12+ and Docker (Docker Desktop or Engine with Compose v2).
- Optional: [DBeaver](https://dbeaver.io/) to inspect the database.

### 1. Environment variables

```bash
cp .env.example .env     # at the repository root; .env is git-ignored
# edit .env and set your own POSTGRES_PASSWORD
```

The same `.env` is read by Docker Compose and by the backend, so the settings cannot drift apart.

| Who connects | `POSTGRES_HOST` | `POSTGRES_PORT` |
| --- | --- | --- |
| FastAPI on your machine (current setup) | `127.0.0.1` | the published port (default `5433`) |
| A future FastAPI container | `postgres` (the Compose service name) | `5432` (container-internal) |

Use `127.0.0.1`, not `localhost`, on your machine: `localhost` can resolve to IPv6 `::1` first, where Docker does not publish the port, which delays or hangs connections. Never use `localhost` between containers. The default host port is `5433` so it does not clash with a PostgreSQL already on `5432`; change `POSTGRES_PORT` if needed.

### 2. Start PostgreSQL

```bash
docker compose up -d postgres     # starts it; data lives in the named volume ritma_postgres_data
docker compose ps                 # wait for "healthy"
docker compose stop postgres      # stop (data is kept)
docker compose down -v            # DESTROYS the local database volume
```

PostgreSQL is published on `127.0.0.1` only.

### 3. Python environment

```bash
cd backend
python3.13 -m venv .venv
source .venv/bin/activate
pip install -c constraints.txt -e ".[dev]"
```

`constraints.txt` pins the exact versions that were tested; `pyproject.toml` holds the version ranges.

### 4. Run the API

```bash
cd backend && source .venv/bin/activate
uvicorn app.main:app --reload --port 8000
```

| Endpoint | Behaviour |
| --- | --- |
| `GET /health` | `200 {"status": "ok"}`. Does not touch the database. |
| `GET /health/db` | Runs `SELECT 1`. `200 {"status": "ok"}`, or `503 {"detail": "Database unavailable"}` with no connection details. |

Interactive docs: http://localhost:8000/docs

### 5. Tests

```bash
cd backend && source .venv/bin/activate
pytest                    # unit tests; need no database or .env
pytest -m integration     # needs PostgreSQL running and a root .env
```

### 6. Migrations (Alembic)

Run from `backend/`. The database URL comes from the application settings; nothing is set in `alembic.ini`. There are no models or migrations yet (Phase 3).

```bash
alembic current                                  # checks connectivity / shows applied revision
alembic revision --autogenerate -m "message"     # create a migration (once models exist)
alembic upgrade head                             # apply migrations
alembic downgrade -1                             # roll back one
```

New models go in `app/models/` and must be imported in `app/models/__init__.py` so autogenerate sees them.

### 7. Connect with DBeaver

New connection → PostgreSQL, with:

| Field | Value |
| --- | --- |
| Host | `127.0.0.1` |
| Port | your `POSTGRES_PORT` (default `5433`) |
| Database | your `POSTGRES_DB` (default `ritma`) |
| Username | your `POSTGRES_USER` (default `ritma`) |
| Password | your `POSTGRES_PASSWORD` from `.env` |

DBeaver is only a client; PostgreSQL is the database engine and runs in Docker. Do not commit saved connection files that contain passwords.
