# GeoHeat Intelligence

A modern, responsive web platform for analysing urban heat, vegetation, population exposure and heat vulnerability
in cities worldwide, by Mahbubul Alam. It combines satellite remote sensing (Landsat, MODIS, Sentinel-2) with open
data in a 250 m vulnerability index, a random-forest "GeoAI" temperature model, year-round date browsing, city
comparison and reports. Built with FastAPI, PostGIS, Python GIS tooling, React, TypeScript and MapLibre, using free
and open-source software and open data only.

Live demo: https://frontend-five-delta-44.vercel.app (Dresden and Dhaka; free hosting, so the first load can take up
to a minute while the API wakes up. Setup: [docs/free-demo-deployment.md](docs/free-demo-deployment.md))

GitHub: https://github.com/Mahbubenvit

> **Status:** All ten stages are complete: project structure, the PostgreSQL/PostGIS database, the FastAPI backend,
> the interactive map frontend, real open-data integration, the GIS analysis pipeline, the refined
> vulnerability index (classification methods, social component, weight sensitivity), the dashboard
> with charts, city comparison and index settings, reports, exports and the Climate Action Planner, and
> testing, CI and production deployment.
> Docs: [architecture](docs/architecture.md) · [database](docs/database.md) · [API guide](docs/api.md) ·
> [data sources](docs/data-sources.md) · [methodology](docs/methodology.md) · [testing](docs/testing.md) ·
> [deployment](docs/deployment.md)

## Repository layout

```
backend/
  app/
    main.py          FastAPI app: middleware, error handlers, routers, in-process worker
    core/            config (env vars), security (Argon2id + JWT), errors, middleware
    api/             deps (auth, roles, pagination), router, routes/<area>.py
    schemas/         Pydantic request/response models (incl. GeoJSON)
    services/        queries: statistics, GeoJSON + upload validation, reports
    gis/uhvi.py      UHVI formula, presets, class breaks (equal / quantile / Fisher–Jenks), main driver
    gis/sensitivity.py  Monte Carlo + one-at-a-time weight sensitivity (class stability per cell)
    gis/social.py    import a social indicator (raster or district polygons) for component S
    gis/sources/     open-data adapters: Nominatim, Overpass, STAC (Planetary Computer), WorldPop
    gis/raster.py    clip remote rasters to a boundary → Cloud-Optimized GeoTIFF
    gis/masks.py     Landsat QA_PIXEL, Sentinel-2 SCL and MODIS QC quality masks
    gis/indicators.py  K→°C, Sentinel-2 offset, NDVI, percentile scaling, hotspots
    gis/grid.py      the analysis grid (city UTM zone) and reprojection onto it
    gis/pipeline.py  per-scene LST/NDVI/population/built-up processing and UHVI components
    services/analysis.py  Stage 6 pipeline: rasters → statistics, population grid, UHVI cells, exports
    services/dashboard.py  chart data: distributions, LST–NDVI fit, exposure by class, drivers, hotspots
    services/planner.py    Climate Action Planner: priority zones + typical measures per driver
    services/exports.py    data bundle (GeoPackage, CSV, GeoTIFF, metadata), single-layer exports
    services/reports.py    PDF/JSON reports: city summary, action plan, comparison
    services/figures.py    matplotlib maps and charts for the PDFs
    services/ingest.py  boundary / green spaces / satellite / population ingestion with provenance
    worker/          DB-backed job queue: runner, handlers, `python -m app.worker`
    models/          SQLAlchemy/GeoAlchemy models (14 tables)
  alembic/           migrations (source of truth for the schema)
  db/                PostGIS init scripts, generated schema.sql
  scripts/           seed, fetch_reference, sample data, create_user, ingest, analyze, smoke_test.sh, dump_schema.sh
  tests/             pytest suite (256 tests, real PostGIS, 94 % coverage)
  Dockerfile         dev and prod images (prod: non-root, app code only)
frontend/
  src/api/           typed API client (types generated from the backend's OpenAPI) + React Query hooks
  src/components/    MapView (MapLibre), CitySearch, CityPanel, StatCards, LayerControl, Sidebar,
                     Dashboard + charts/ (Recharts), Comparison, ModelSettings, …
  src/lib/           formatting (missing → "No data"), UHVI classes/colours, layers & modules
  src/**/*.test.tsx  Vitest + Testing Library (fixtures captured from the real API)
  Dockerfile         builds the app and serves it with Caddy
deploy/              Caddyfile (HTTPS, security headers), backup.sh, restore.sh
docker-compose.prod.yml  production stack: db, api, worker, web
.github/workflows/   CI: lint, tests with coverage, production images, end-to-end smoke test
docs/                architecture, database, API guide, data sources, methodology, testing, deployment
```

## Prerequisites

* **Option A, Docker:** Docker Desktop (or Docker Engine) with Compose v2.
* **Option B, local:** Python 3.12+ and PostgreSQL 15+ with PostGIS 3.3+. On macOS, `brew install postgresql@16 postgis` or Postgres.app both work.
* **Reference data:** two Natural Earth GeoJSON files in `backend/data/cache/`. Run
  `python -m scripts.fetch_reference` from `backend/` to download them and verify their checksums, or get them from
  <https://github.com/nvkelso/natural-earth-vector/tree/master/geojson>:
  * `ne_50m_admin_0_countries.geojson`
  * `ne_10m_populated_places_simple.geojson`

## Option A – Docker

```bash
cp .env.example .env                       # then set GEOHEAT_SECRET_KEY (see the file)
docker compose up -d db                    # PostGIS; also creates geoheat_test
docker compose run --rm api alembic upgrade head
docker compose run --rm api python -m scripts.seed --with-sample-analysis
docker compose run --rm api python -m scripts.create_user --email you@example.org --role admin
docker compose up api worker frontend      # API :8000, worker, frontend :5173
```

Then open **http://localhost:5173** for the app, or **http://localhost:8000/docs** for the API. To run the tests: `docker compose run --rm api pytest`.

## Option B – Local Python

```bash
# 1. Role and databases (once; matches GEOHEAT_DATABASE_URL in .env.example)
psql -d postgres -c "CREATE ROLE geoheat LOGIN PASSWORD 'geoheat' CREATEDB"
createdb -O geoheat geoheat && createdb -O geoheat geoheat_test
psql -d geoheat      -f backend/db/init/01_extensions.sql
psql -d geoheat_test -f backend/db/init/01_extensions.sql

# 2. Python environment
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp ../.env.example ../.env                 # adjust GEOHEAT_DATABASE_URL if needed

# 3. Schema, data and first admin
alembic upgrade head
python -m scripts.seed --with-sample-analysis      # omit the flag for real reference data only
python -m scripts.create_user --email you@example.org --name "Your Name" --role admin

# 4. Run
uvicorn app.main:app --reload                       # http://localhost:8000/docs
```

**5. Frontend** (second Terminal tab; needs Node.js 20.19+ – check with `node --version`):

```bash
cd frontend
npm install
npm run dev                                         # http://localhost:5173
```

Vite forwards `/api` to the backend on port 8000, so keep uvicorn running. The base map comes from
[OpenFreeMap](https://openfreemap.org) (free, no API key); if it is unreachable the app switches to an offline
background and keeps showing the analysis layers.

With `GEOHEAT_WORKER_IN_PROCESS=true` (the default), background jobs run inside the API process.
For a separate worker, set it to `false` and run `python -m app.worker` in a second terminal.

## Troubleshooting

* **`permission denied to create extension "postgis"` / `PostGIS is not enabled in the test database`.**
  The database URL points at a server or database without PostGIS. Put both `GEOHEAT_DATABASE_URL` and
  `GEOHEAT_TEST_DATABASE_URL` on the same PostGIS-enabled server, and run `db/init/01_extensions.sql`
  once in each database as a superuser.
* **`The EPSG code is unknown … proj.db … DATABASE.LAYOUT.VERSION`.** Anaconda's `base` environment
  exports an old `PROJ_LIB`. The app now ignores PROJ/GDAL paths from outside its own environment. You can
  also run `conda deactivate` first.
* **`nominatim.openstreetmap.org refused access (HTTP 403)`.** Set `GEOHEAT_CONTACT_EMAIL` in `.env` to
  your real address. If Nominatim still blocks you, the boundary step automatically falls back to Overpass.
* **The ingest script reports `… unreachable` or `HTTP 429`.** A data service is down or rate-limiting
  you. Wait a few minutes and re-run: completed steps are kept and responses are cached.
* **`no_suitable_scenes` for Landsat or Sentinel-2.** Clouds covered the city in the chosen period. Try
  `--max-cloud 40` or a longer `--start/--end` range.
* **`ERROR: GDAL >= 3.8 is required for rasterio`.** pip was trying to compile rasterio because the
  newest release has no prebuilt wheel for your macOS version. It then found an old GDAL, typically
  Anaconda's in `/opt/anaconda3/bin`. `requirements.txt` sets `--prefer-binary` to avoid this. If it still
  happens, run `pip install --only-binary=:all: -r requirements-dev.txt`. Never install GDAL just for this.
* **`No module named 'geoalchemy2'` / `'pydantic'`.** The install step failed, so commands fell back to
  another Python. With Conda, run `conda deactivate` before creating the venv, check that
  `which python` points into `backend/.venv`, and reinstall.
* **The map area stays blank or grey.** Check the browser console: WebGL must be available. Remote desktops and some VMs disable it.
* **`npm install` fails or the frontend won't start.** Use Node 20.19+ (`nvm install --lts && nvm use --lts`).
* **zsh: `Got unexpected extra arguments (# …)`.** zsh doesn't treat `#` as a comment in an interactive
  shell. Paste commands without trailing comments, or run `setopt interactivecomments`.
* **`connection refused` / `role "geoheat" does not exist`.** Start PostgreSQL, then create the role and
  databases as described in Option B, step 1.

## Testing each component

| What | Command (from `backend/`) |
|---|---|
| Everything (256 tests) | `pytest` |
| With coverage (fails under 90 %) | `pytest --cov` |
| Lint | `ruff check .` |
| GIS analysis pipeline (synthetic city with known answers) | `pytest tests/test_analysis.py` |
| UHVI methods: breaks, S, sensitivity, social import | `pytest tests/test_uhvi_methods.py` |
| Dashboard chart data | `pytest tests/test_dashboard.py` |
| Scene picker | `pytest tests/test_scene_picker.py` |
| Planner zones, exports, PDF reports | `pytest tests/test_planner_exports.py` |
| Open-data ingestion (offline fakes, real GeoTIFF clipping) | `pytest tests/test_ingest.py` |
| Database: schema, migrations, constraints, seed | `pytest tests/test_database.py` |
| Auth and roles | `pytest tests/test_api_auth.py` |
| Places, search, GeoJSON, rate limiting, OpenAPI | `pytest tests/test_api_places.py` |
| City results and datasets | `pytest tests/test_api_results.py` |
| Projects and spatial-file upload validation | `pytest tests/test_api_projects.py` |
| Background jobs, including concurrent workers | `pytest tests/test_api_analysis.py` |
| Reports (PDF/JSON) | `pytest tests/test_api_reports.py` |
| UHVI maths (no DB needed) | `pytest tests/test_uhvi.py` |
| Frontend unit/component tests (75) | `cd frontend && npm test` |
| Frontend coverage (fails under 60 % lines) / lint | `npm run test:coverage` / `npm run lint` |
| Frontend type check / production build | `npm run typecheck` / `npm run build` |
| Live end-to-end check against a running server | `BASE=http://localhost:8000/api ADMIN_EMAIL=… ADMIN_PASSWORD=… scripts/smoke_test.sh` |
| Models match migrations | `alembic check` |

The tests use `GEOHEAT_TEST_DATABASE_URL` (default `…/geoheat_test`). They migrate it from scratch, seed it and clean up after themselves.
See [docs/testing.md](docs/testing.md) for what each layer checks and how CI runs them.

## Using the API quickly

```bash
# Public reads
curl "localhost:8000/api/cities/search?q=dresdn"
curl "localhost:8000/api/cities/835/statistics"
curl "localhost:8000/api/cities/835/vulnerability?classification=High"   # GeoJSON

# Log in and run an analysis
TOKEN=$(curl -s -X POST localhost:8000/api/auth/login \
  -d "username=you@example.org&password=…" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -X POST localhost:8000/api/analysis/run -H "Authorization: Bearer $TOKEN" \
  -H "content-type: application/json" \
  -d '{"city_id": 835, "parameters": {"weights": {"H":0.25,"P":0.25,"G":0.25,"B":0.25}}}'
```

City ids depend on seed order. Look them up with `/api/cities/search`. The full guide is in [docs/api.md](docs/api.md).

## Real data for a city (Stage 5)

Fetch the OSM boundary, OSM green spaces, Landsat 8/9, Sentinel-2, MODIS day/night LST, ESA WorldCover and
WorldPop for a city. Everything is free and needs no keys. Run it from a terminal with internet access:

```bash
cd backend && source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.ingest --city DEU-DRESDEN
```

It takes a few minutes and prints progress and a summary. Re-running is safe. Analysts can also click
**Fetch open data for this city** in the app. Details, options and licences are in
[docs/data-sources.md](docs/data-sources.md).

## Heat analysis for a city (Stage 6)

After Stage 5 has fetched the data, turn it into results:

```bash
cd backend && source .venv/bin/activate
python -m scripts.analyze --city DEU-DRESDEN
```

This runs in seconds. It stores:

* surface-temperature statistics per Landsat and MODIS scene, in °C with clouds masked;
* NDVI statistics per Sentinel-2 scene;
* a 250 m population grid;
* one UHVI value per grid cell.

It also writes GeoTIFF and GeoJSON exports under `data/rasters/<CITY>/analysis/`, which open directly in
QGIS. The map and dashboard then show the real results instead of sample data. Analysts can also click
**Run heat analysis** in the app, which offers downloads when it finishes.

Options: `--resolution 500`, `--weights 0.5,0.2,0.2,0.1`, `--hotspot-k 1.5`, `--ndvi-threshold 0.3`,
`--json`. How each layer is computed, and what the numbers do and don't mean, is in
[docs/methodology.md](docs/methodology.md).

## Refining the vulnerability index (Stage 7)

```bash
cd backend && source .venv/bin/activate
alembic upgrade head
python -m scripts.analyze --city DEU-DRESDEN --method jenks --sensitivity
```

* **Class breaks:**
  * `--method equal_interval` (fixed 20/40/60/80, the default and comparable between runs);
  * `quantile` (a fifth of the cells per class);
  * `jenks` (natural breaks).

  The legend shows the breaks in use.
* **Weights:** set them with `--weights 0.5,0.2,0.2,0.1`, or pick a preset with `--preset equal`,
  `heat_focused` or `with_social`.
* **Sensitivity:** `--sensitivity` (or `--sensitivity-only` for the latest run) draws 500 random weightings
  and reports:
  * how many cells keep their class;
  * whether High and Very High areas stay high;
  * which weight matters most.

  In the app, the **Class robustness** layer maps the result and the **Main driver** layer shows which
  component drives each cell.
* **Social sensitivity (S):** import a real indicator that varies within the city. This can be a census
  grid or district statistics, for example the share of residents aged 65+:

  ```bash
  python -m scripts.ingest --city DEU-DRESDEN --steps social --social-file districts.gpkg \
    --social-attribute share_65plus --social-name "Share aged 65+" --social-source "City of Dresden, 2023"
  python -m scripts.analyze --city DEU-DRESDEN --preset with_social
  ```

  Global grids such as WorldPop age structures aren't used for this, because inside one city they are
  nearly constant. [docs/methodology.md](docs/methodology.md) explains why.

## Dashboard and charts (Stage 8)

```bash
cd backend && source .venv/bin/activate
alembic upgrade head
python -m scripts.analyze --city DEU-DRESDEN
```

Re-run the analysis once after upgrading: each UHVI cell now also stores its inputs (°C, NDVI, people,
built-up %), which the charts need. Then open a city and use the **Map | Dashboard** switch at the top
right. Each module shows its own charts, and every chart states its takeaway in a sentence and has a
**Table** view:

| Module | Charts |
|---|---|
| **Heat Analysis** | Surface temperature per scene (Landsat and MODIS, day and night), the LST distribution, LST by built-up share, and LST against vegetation |
| **Vegetation Analysis** | LST against NDVI with the fitted cooling relationship, the NDVI distribution, and NDVI per scene |
| **Population Exposure** | Residents per UHVI class, the main driver per cell, and the top-10 cells (📍 shows a cell on the map) |
| **Vulnerability Index** | The UHVI distribution with the run's class breaks, what makes each class high (component contributions), drivers, and hotspots |
| **Global Explorer** | An overview of the above |

Two modules are now built:

* **City Comparison:** charts 2–10 cities side by side, with each value's date. It deliberately leaves out
  the UHVI, which isn't comparable between cities. *Cities with results* lists every city that has been
  processed, so you can add it with one click. A city without results shows "No data" and a note on how to
  process it.
* **Index Settings:** for analysts. It has weight presets and sliders, the class-break method,
  *Recompute UHVI*, and *Test sensitivity*.

Dresden, August 2026, real data:

* Each +0.1 NDVI goes with 1.7 °C cooler surfaces (r = −0.86).
* Cells over 90 % built-up average 45.5 °C, against 39.3 °C in cells under 10 % built-up.

### Accounts

Visitors can **Log in → Create one** to make a viewer account (unless `GEOHEAT_ALLOW_REGISTRATION=false`,
the production default). Analyst and admin roles are granted by an administrator.

### Browsing processed dates

Anyone, without an account, can open a city and pick a date under **Browse by date** to read that pass's
surface temperature or NDVI, with the satellite and resolution. Only dates already processed are listed, and
nothing is downloaded or recomputed. The vulnerability index doesn't follow this choice; the panel lists the
satellite dates it was built from.

### Year-round history

```bash
cd backend && source .venv/bin/activate
python -m scripts.backfill --city DEU-DRESDEN        # last 12 months
```

Measures every Landsat (temperature) and Sentinel-2 (NDVI) pass with at most 60 % scene cloud, keeps passes
where at least half of the city is usable, stores only the numbers and deletes the images. The dates appear
under **Browse by date**; maps, the vulnerability index, headline cards and the AI model are not affected.
Safe to stop and re-run, and re-running later adds new passes.

Once a city has history, the running backend (or the standalone worker) checks once a day for new passes and
catches up after a break. Set `GEOHEAT_HISTORY_AUTO_UPDATE=false` to turn this off.

### Choosing satellite dates

Satellites photograph a city only on certain days: Landsat 8/9 about every 8 days, Sentinel-2 about every
5, MODIS daily. Many of those days are cloudy. Analysts can choose which days to use under
**Choose satellite dates…** in the city panel:

1. Pick **Landsat** (temperature) or **Sentinel-2** (vegetation) and a period. The default is the last
   12 months.
2. See every pass with its cloud cover. Use the slider to hide cloudy ones; already stored days are
   pre-selected.
3. Tick the days you want, then click **Download and analyse**. Only missing days are downloaded, and the
   analysis then uses exactly the chosen days. Each map cell takes the median over the chosen days.
   `result_summary.scenes_used` records them.

The same through the API:

* `GET /api/cities/{id}/scenes?dataset=landsat&start=…&end=…` lists the passes.
* A job `ingest_satellite` with `scene_ids` downloads chosen days.
* A job `full` with `scene_ids` analyses only those.

## AI temperature model

A random forest estimates daytime land surface temperature on the 250 m grid from NDVI, built-up share and
population (each cell and its neighbours). It is tested on whole 2 km blocks left out of training, and compared
with linear regression and with guessing the average.

```bash
cd backend && source .venv/bin/activate
pip install -r requirements-ml.txt
python -m scripts.train_lst_model --city DEU-DRESDEN
```

Then open the city and choose **AI Temperature Model**. Re-train after re-analysing a city. It estimates, it
doesn't forecast, and its input influences are associations, not causes.

## Reports, exports and the action planner (Stage 9)

```bash
cd backend && source .venv/bin/activate
pip install -r requirements.txt          # adds matplotlib (maps and charts in PDFs)
```

* **Climate Action Planner:** open a city, pick the module, then switch between **Map** (zones outlined) and
  **Zones**.
  * A priority zone is a contiguous group of the city's most vulnerable cells: the top 10 % by UHVI, which
    you can change to 5–20 %.
  * Zones are ranked by vulnerability-weighted residents (Σ residents × UHVI/100).
  * Each zone shows its main driver and typical measures for it. The measures are options to examine
    locally, from WHO and US EPA guidance; no cooling effect, cost or feasibility is estimated.
  * 📍 flies the map to a zone, and **Action plan (PDF)** downloads the plan.
* **Reports and Exports** module:
  * **Heat summary** PDF: key findings computed from the data, UHVI and temperature maps, charts,
    indicators, the satellite scenes used, method, caveats, sources and licences.
  * **Action plan** PDF.
  * **City comparison** PDF.
  * JSON versions of all three.
  * **Download data**, open to everyone:
    * a **ZIP bundle**: `geoheat.gpkg` with the cells, priority zones, boundary and green spaces for QGIS;
      CSV tables; the run's GeoTIFFs; `run.json` with the scenes used; `metadata.json`; and a README with
      caveats and licences;
    * or single files: cells as GeoPackage or CSV, zones as GeoJSON.

API:

| Request | Returns |
|---|---|
| `GET /api/cities/{id}/priority-zones?top_percent=10` | priority zones |
| `GET /api/cities/{id}/export?format=bundle\|gpkg\|geojson\|csv&layer=cells\|zones` | data exports |
| `POST /api/reports/generate` with `report_type` `city_summary`, `action_plan` or `city_comparison` | a report |

The pytest run now shows no warnings. Two notices from third-party libraries (rasterio's matrix maths,
Starlette's test client) don't affect results and are filtered in `pytest.ini`.

## Testing and deployment (Stage 10)

```bash
cd backend && source .venv/bin/activate
pip install -r requirements-dev.txt
cd ../frontend && npm install
```

The first adds ruff and pytest-cov; the second adds eslint and the coverage tool.

* **CI** (`.github/workflows/ci.yml`, free on GitHub) runs on every push and pull request:
  * backend: ruff, the migration round trip, `alembic check`, pytest with coverage ≥ 90 %;
  * frontend: eslint, type check, vitest with coverage ≥ 60 % lines, production build;
  * e2e: builds the production images, starts the full stack and runs the smoke test through Caddy.
* **Production** is one command on any Linux server with Docker:
  `docker compose -f docker-compose.prod.yml up -d --build`.
  * Caddy gets HTTPS certificates from Let's Encrypt automatically and sends strict security headers.
  * Migrations run on start.
  * The API and worker run as a non-root user.
  * `deploy/backup.sh` and `deploy/restore.sh` handle backups.
  * Step by step: [docs/deployment.md](docs/deployment.md).

## Frontend features (Stage 4)

* **Layout:** a left sidebar with the nine modules, a world map, and a right panel for the selected city. On phones the panel becomes a bottom sheet.
* **City search:** typo-tolerant search across ~7,300 cities (`/` focuses the box), with keyboard navigation. The URL keeps the view (`#city=835&module=heat`), so links can be shared.
* **Map layers:** UHVI classes, heat score (H), lack of vegetation (G), population grid and green spaces, each with a legend. Hovering over a cell shows the scores behind its colour.
* **Dashboard cards:** average LST, hotspot area, population exposed, average NDVI and UHVI. Each value carries its date, and a missing value shows as "No data".
* **City panel:** LST (day and night) with the explanation that it isn't air temperature, NDVI, exposure, a chart of UHVI classes, and notes.
* **Sample data:** synthetic values carry a **SAMPLE DATA** badge wherever they appear.
* **Accounts:** log in, and download a PDF summary for the selected city.
* **Planned modules:** Climate Action Planner, City Comparison, Reports and Settings are marked with their stage.
* **Regenerating API types:** after a backend change, start the API and run `cd frontend && npm run gen:api`.

## Configuration

All settings are environment variables with the `GEOHEAT_` prefix. They are read from `.env` and documented in
[`.env.example`](.env.example). Before any deployment, change these:

* `GEOHEAT_SECRET_KEY`: production refuses to start with the default or a key shorter than 32 characters.
* `GEOHEAT_CORS_ORIGINS`
* `GEOHEAT_ALLOW_REGISTRATION`
* the rate and upload limits

## Data integrity principles

* Missing data is stored and returned as `null`, never `0`.
* Every result records its sensor, scene, acquisition date and source licence.
* Synthetic development data carries `is_sample = true`. That flag propagates into job results and reports, and reports print a warning banner.
* Sentinel-2 is used for NDVI only. LST comes from Landsat thermal bands or MODIS.
* The UHVI weights are an initial model, not a validated one. The weights are configurable per run and stored with every result.
