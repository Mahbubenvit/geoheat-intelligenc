# Testing GeoHeat Intelligence

There are four layers of checks. CI runs all of them on every push and pull request
(`.github/workflows/ci.yml`).

| Layer | What it proves | Command | Gate |
|---|---|---|---|
| Lint | code style, unused imports, likely bugs, timezone-naive datetimes | `ruff check .` (backend), `npm run lint` (frontend) | zero findings |
| Backend tests | API, database, GIS pipeline, UHVI, reports, against a real PostGIS | `pytest --cov` | all pass, coverage ≥ 90 % |
| Frontend tests | components, hooks, formatting, map layers (fixtures from the real API) | `npm run test:coverage` | all pass, lines ≥ 60 % |
| Migrations | the schema is built from migrations alone and matches the models | `alembic upgrade head && alembic check` | no differences |
| End-to-end | the production images work together through the web server | `scripts/smoke_test.sh` | prints `OK` |

## Backend

From `backend/`, with the virtual environment active and PostGIS running:

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
pytest --cov
pytest --cov --cov-report=html
pytest tests/test_analysis.py -k hotspot -x
```

* Tests use `GEOHEAT_TEST_DATABASE_URL` (default `…/geoheat_test`). The suite migrates that database from
  scratch, seeds it and cleans up after itself. Never point it at the production database.
* No network is needed. Open-data services (Nominatim, Overpass, STAC, WorldPop) are replaced by offline fakes,
  and rasters are synthetic GeoTIFFs with known answers (e.g. a park that must be cooler than the centre).
* Shared fixtures live in `tests/shared_fixtures.py`. Each test module can use them without importing.
* `ruff check . --fix` fixes import order and simple modernisations automatically. The rules are in `ruff.toml`.
* Coverage settings are in `.coveragerc`. The HTML report is written to `htmlcov/index.html`.

## Frontend

From `frontend/`:

```bash
npm install
npm run lint
npm run typecheck
npm test
npm run test:coverage
npm run build
```

`npm run test:coverage` writes `coverage/index.html`. Tests use fixtures captured from the real API, so a backend
response change shows up as a failing frontend test.

## Migrations

```bash
alembic upgrade head
alembic check
alembic downgrade base && alembic upgrade head
```

`alembic check` fails if a model was changed without a migration. CI also runs the downgrade/upgrade round trip
on an empty database.

## End-to-end smoke test

`backend/scripts/smoke_test.sh` drives a running server the way a user would. It checks health, login, search,
GeoJSON, an analysis job, sensitivity, dashboard data, priority zones, PDF reports (magic bytes), ZIP and CSV
exports, and that anonymous and invalid requests are refused. With `WEB` set it also checks the web server:
the app, an SPA deep link, and the CSP and `nosniff` headers.

```bash
BASE=http://localhost:8000/api ADMIN_EMAIL=you@example.org ADMIN_PASSWORD='…' bash scripts/smoke_test.sh
BASE=http://localhost/api WEB=http://localhost ADMIN_EMAIL=… ADMIN_PASSWORD='…' bash scripts/smoke_test.sh
```

The first form runs against the development server. The second runs against the production stack. The database
must have been seeded with `--with-sample-analysis`.

## Running CI locally

The `e2e` job in CI is a full production rehearsal. To reproduce it on a machine with Docker:

```bash
cp .env.production.example .env
```

Then set `SITE_ADDRESS=:80`, `GEOHEAT_CORS_ORIGINS=http://localhost` and generated values for
`POSTGRES_PASSWORD` and `GEOHEAT_SECRET_KEY` in `.env`, and run:

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec api python -m scripts.fetch_reference
docker compose -f docker-compose.prod.yml exec api python -m scripts.seed --with-sample-analysis
docker compose -f docker-compose.prod.yml exec -e GEOHEAT_NEW_USER_PASSWORD='ci-Admin-Passw0rd!' api python -m scripts.create_user --email ci@geoheat.dev --role admin
BASE=http://localhost/api WEB=http://localhost ADMIN_EMAIL=ci@geoheat.dev ADMIN_PASSWORD='ci-Admin-Passw0rd!' bash backend/scripts/smoke_test.sh
docker compose -f docker-compose.prod.yml down -v
```

## What the tests cannot tell you

The tests prove that the software computes what it is designed to compute. They do not validate the science.
Land surface temperature is not air temperature, Sentinel-2 has no thermal band, and the UHVI weights are
expert-set, not fitted to health outcomes. See [methodology](methodology.md) for the limitations.
