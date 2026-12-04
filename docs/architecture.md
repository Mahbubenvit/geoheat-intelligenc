# GeoHeat Intelligence – Architecture

## Layers

```
 Global satellite & geospatial datasets
 Landsat C2 L2 · Sentinel-2 L2A · MODIS LST · ESA WorldCover · GHSL · WorldPop · OSM
        │  STAC (Microsoft Planetary Computer) / Overpass / Nominatim / optional Earth Engine
        ▼
 Python GIS processing  (backend/app/gis, run as background jobs)
 clip → cloud-mask → LST / NDVI → resample to analysis grid → normalise → UHVI → classify
        │                                  │
        ▼                                  ▼
 Object storage                     PostgreSQL + PostGIS
 GeoTIFF / COG rasters              metadata, statistics, vector results,
 (file:// locally, S3/R2 in prod)   raster URLs (never pixels), jobs, users
        └──────────────┬───────────────────┘
                       ▼
               FastAPI backend  (/api/…, OpenAPI docs at /docs)
                       ▼
          React + MapLibre frontend (Vite, Tailwind, Recharts)
          Global map · Dashboard · Analysis · Reports
```

## Key decisions

| Decision | Why |
|---|---|
| **Rasters in object storage, references in PostGIS** | Rasters are large and read by tile/window; PostgreSQL stores `raster_storage_url`, band info, dates and statistics. |
| **EPSG:4326 storage, ellipsoidal or UTM maths** | One storage CRS keeps joins simple. Areas use `ST_Area(geom::geography)` (generated columns) in SQL, or a local UTM zone in Python. Never square degrees. |
| **STAC (Planetary Computer) as the default data access** | Anonymous, global, cloud-optimised GeoTIFFs for Landsat, Sentinel-2, MODIS and WorldCover, so no credentials are needed for the MVP. Earth Engine is an optional backend. |
| **CHECK constraints in the database** | Validation holds for every writer (API, pipeline, psql). Examples: LST must be plausible °C, NDVI in [-1, 1], and UHVI 0–100 with a class only when there is a score. |
| **NULL means no-data** | Missing pixels, cells and populations are NULL, never 0. Coverage is recorded in `valid_pixel_fraction`. |
| **Provenance on every result** | Statistics link to the `satellite_observations` row (sensor, scene, acquisition date) and `data_sources` (licence). UHVI rows store `weights` and `model_version`. |
| **Sample data is opt-in and flagged** | `is_sample = true` on every synthetic row. The API (Stage 3) will expose the flag. |
| **Background jobs via `analysis_jobs`** | A PostgreSQL-backed queue claimed with `FOR UPDATE SKIP LOCKED`. No Redis or broker is needed. Workers run in-process (dev) or as `python -m app.worker` processes (any number). |
| **Auth: Argon2id + short-lived JWT, roles from DB** | Standard, dependency-light, stateless tokens. Roles are re-read per request so revocation and demotion apply immediately. |
| **Frontend talks only to its own origin** | Vite proxies `/api` in development, so there's no CORS setup and no backend URL in the code. A deployed build sets `VITE_API_URL`. |
| **API types generated from OpenAPI** | `npm run gen:api` regenerates `src/api/schema.ts`, so a backend schema change becomes a frontend type error, not a runtime bug. |
| **Keyless base map with offline fallback** | OpenFreeMap vector tiles (no account). If the style fails, a local background keeps the analysis layers usable. |
| **Ingestion stores inputs, not indicators** | Clipped source rasters (COGs, source CRS) plus full provenance. LST, NDVI and UHVI are derived reproducibly from them in Stage 6 (`app/gis/pipeline.py`, see [methodology](methodology.md)). |
| **Adapters behind injectable interfaces** | Nominatim, Overpass, STAC and WorldPop return plain Python objects, so they're tested offline with faithful fakes and real GeoTIFF clipping. |
| **Layered backend** | routes (HTTP) → services (queries) → models; `gis/` holds pure, unit-testable science code. |

## Scientific guard-rails (enforced or documented)

* Sentinel-2 has **no thermal band**. LST comes from Landsat 8/9 ST_B10 (100 m native, 30 m delivered) or MODIS (1 km, day and night).
* LST is the radiative **surface** temperature, not air temperature. The UI will explain this.
* The UHVI weights (0.40 H, 0.30 P, 0.20 G, 0.10 B) are an initial, unvalidated model. They are stored with each result and can be configured per run.

## Stage status

| Stage | Status |
|---|---|
| 1 Project structure & architecture | ✅ |
| 2 PostgreSQL/PostGIS database | ✅ schema, migration, seed, tests |
| 3 FastAPI backend | ✅ auth/RBAC, 34 endpoints, GeoJSON, uploads, jobs, reports, 147 tests |
| 4 Global interactive map | ✅ React/TS/Vite/Tailwind/MapLibre app, typed API client, 31 tests |
| 5 Real data integration | ✅ OSM boundary & green spaces, Landsat/Sentinel-2/MODIS/WorldCover via STAC, WorldPop → COGs + provenance |
| 6 GIS analysis pipeline | next |
| 7–10 | planned |
