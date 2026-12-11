# API guide

The interactive documentation is generated from the code. With the server running:

* **Swagger UI:** <http://localhost:8000/docs>. Click **Authorize** and log in with your e-mail and password.
* **ReDoc:** <http://localhost:8000/redoc>
* **OpenAPI JSON:** <http://localhost:8000/openapi.json>, for generating the frontend client.

## Conventions

| Topic | Rule |
|---|---|
| Base path | `/api` |
| Auth | `Authorization: Bearer <JWT>` from `POST /api/auth/login`. The login form takes `username` (your e-mail) and `password`. |
| Pagination | `limit` (1–200, default 50) and `offset`. Responses look like `{items, total, limit, offset}`. GeoJSON endpoints allow `limit` up to 5,000. |
| Spatial data | GeoJSON (RFC 7946), WGS 84 lon/lat, 6 decimals. A `metadata` member carries `total`, provenance and `is_sample`. |
| Spatial filter | `bbox=minLon,minLat,maxLon,maxLat` |
| Missing data | `null`, never `0`. Statistics endpoints explain gaps in `notes`. |
| Errors | `{"error": {"code", "message", "details"?, "request_id"}}`. Send `X-Request-ID` to correlate with server logs. |
| Status codes | 400/422 validation · 401 not logged in · 403 role too low · 404 not found (also for private resources of others) · 409 conflict · 413/415 upload · 429 rate limited (`Retry-After`) |

## Roles

| Role | Adds |
|---|---|
| anonymous | read countries, cities, results, datasets, public projects |
| viewer | generate and download own reports, list own jobs |
| analyst | create projects, upload areas, run analyses |
| admin | manage users and the dataset catalogue, see all projects, jobs and reports |

Self-registration creates viewers. Create the first admin with `python -m scripts.create_user --role admin`.
Roles are checked against the database on every request, so a demotion takes effect immediately.

## Endpoints

**Auth and users**

| Method | Path | Role |
|---|---|---|
| POST | `/api/auth/register` | – |
| POST | `/api/auth/login` | – |
| GET | `/api/auth/me` | any |
| GET | `/api/users?role=&q=` | admin |
| PATCH | `/api/users/{id}` (role, is_active, name) | admin |

**Places**

| Method | Path | Notes |
|---|---|---|
| GET | `/api/countries?continent=&q=` | paginated |
| GET | `/api/countries/{iso3}?simplify=` | GeoJSON Feature |
| GET | `/api/cities?country=&continent=&min_population=&has_boundary=&bbox=&sort=` | paginated |
| GET | `/api/cities/search?q=&country=&limit=` | typo-tolerant (trigram) |
| GET | `/api/cities/{id}` | boundary (or `null`) and data availability |
| GET | `/api/cities/compare?ids=1,2,3` | 2–10 cities |
| GET | `/api/cities/analysed` | cities with processed results (latest date, UHVI yes/no, sample or real) |

**City results**

| Method | Path | Returns |
|---|---|---|
| GET | `/api/cities/{id}/statistics` | dashboard summary with dates, sources and notes |
| GET | `/api/cities/{id}/heat?time_of_day=&date_from=&date_to=` | paginated LST stats with provenance |
| GET | `/api/cities/{id}/vegetation?date_from=&date_to=` | paginated NDVI stats |
| GET | `/api/cities/{id}/observations?product_type=&max_cloud=` | satellite products behind the stats |
| GET | `/api/cities/{id}/population?year=&source=&bbox=` | GeoJSON grid cells |
| GET | `/api/cities/{id}/vulnerability?job_id=&classification=&min_uhvi=&bbox=` | GeoJSON UHVI units |
| GET | `/api/cities/{id}/green-spaces?green_space_type=&min_area_m2=&public_only=` | GeoJSON |

**Datasets**

| Method | Path | Role |
|---|---|---|
| GET | `/api/datasets?q=&license=` | – |
| GET | `/api/datasets/{id}` | – |
| POST | `/api/datasets` | admin |
| PATCH | `/api/datasets/{id}` | admin |

**Projects**

| Method | Path | Role |
|---|---|---|
| GET | `/api/projects?scope=mine\|public\|all&city_id=` | any (`all` = admin) |
| POST | `/api/projects` | analyst |
| GET | `/api/projects/{id}` | owner, admin, or anyone if public |
| PATCH / DELETE | `/api/projects/{id}` | owner or admin |
| GET | `/api/projects/{id}/areas` | as for GET project (GeoJSON) |
| POST | `/api/projects/{id}/areas` (multipart `file`) | analyst and owner or admin |
| DELETE | `/api/projects/{id}/areas/{area_id}` | owner or admin |

**Analysis**

| Method | Path | Role |
|---|---|---|
| POST | `/api/analysis/run` | analyst. Returns 202 and a `Location` header. |
| GET | `/api/analysis/jobs?status=&city_id=&project_id=` | own jobs (admin: all) |
| GET | `/api/analysis/jobs/{id}` | owner or admin |
| POST | `/api/analysis/jobs/{id}/cancel` | owner or admin; queued jobs only |
| GET | `/api/analysis/jobs/{id}/results` | owner or admin (GeoJSON; `vulnerability` and `full` jobs) |
| GET | `/api/cities/{id}/scenes?dataset=&start=&end=` | analyst; every Landsat / Sentinel-2 / MODIS pass over the city in a period (live STAC search, ≤ ~1 year) with `cloud_cover`, `coverage`, `usable`, `downloaded` |
| GET | `/api/cities/{id}/priority-zones?top_percent=10&by_class=false&min_cells=2&limit=20` | public; Climate Action Planner zones (GeoJSON + `metadata`: selection, threshold, ranking, caveat, references) |
| GET | `/api/cities/{id}/export?format=bundle\|gpkg\|geojson\|csv&layer=cells\|zones` | public; latest run (real first). `bundle` = ZIP with GeoPackage, CSVs, GeoTIFFs, `run.json`, `metadata.json`, README; 404 `no_results` before any analysis |
| GET | `/api/cities/{id}/dashboard` | public; chart data from the latest run (real first): histograms of LST / NDVI / UHVI, LST–NDVI regression, LST by built-up share, residents and component contributions per class, drivers, top-10 cells, per-scene time series |
| GET | `/api/analysis/uhvi-model` | public; components, default weights, presets, classification methods |
| GET | `/api/cities/{id}/social-indicator` | public; the imported S indicator or `null` |
| POST | `/api/cities/{id}/social-indicator` | analyst; multipart upload (GeoTIFF / GeoPackage / GeoJSON) + `name`, `source`, `attribute`, `year`, `license`, `higher_is_more_vulnerable` |
| GET | `/api/analysis/jobs/{id}/files/{name}` | owner or admin; exports of a succeeded `full` job (GeoTIFF / GeoJSON) |

**Reports**

| Method | Path | Role |
|---|---|---|
| POST | `/api/reports/generate` (`city_summary` or `city_comparison`, `pdf` or `json`) | viewer |
| GET | `/api/reports` | own (admin: all) |
| GET | `/api/reports/{id}` | owner or admin |
| GET | `/api/reports/{id}/download` | owner or admin |

**System**

| Method | Path |
|---|---|
| GET | `/api/health` (DB, PostGIS, schema revision, queue depth) |

## Uploading analysis areas

`POST /api/projects/{id}/areas` accepts a GeoJSON FeatureCollection, a Feature, or a bare Polygon or
MultiPolygon. `properties.name` names each area. Uploads are all-or-nothing: if any feature fails,
nothing is saved and every problem is listed in `error.details`.

| Check | Rejection |
|---|---|
| Size > `GEOHEAT_MAX_UPLOAD_BYTES` (5 MiB) | 413 `file_too_large` |
| More than `GEOHEAT_MAX_UPLOAD_FEATURES` (500) features | 413 `too_many_features` |
| Not JSON / not GeoJSON | 422 `invalid_geojson` |
| Non-WGS 84 `crs` member | 422 `unsupported_crs` |
| Coordinates outside lon/lat range (a projected file) | 422, with a hint to reproject |
| Not Polygon/MultiPolygon | 422 |
| Invalid geometry | repaired with `make_valid` plus a warning; 422 if it can't be repaired |
| Area > `GEOHEAT_MAX_UPLOAD_AREA_KM2` (geodesic) | 422 |
| Outside the city boundary, or > 100 km from its centre | 422 (this catches swapped lat/lon) |
| Duplicate names | 422 within the file; 409 against existing areas |

## Background jobs

Jobs are rows in `analysis_jobs`. Each worker claims the oldest queued job with
`SELECT … FOR UPDATE SKIP LOCKED`, which is safe with any number of workers. Each job runs in its own
transaction, so a failure leaves no partial results. Jobs left `running` by a crashed worker are failed
after `GEOHEAT_JOB_STALE_AFTER_MINUTES`. Each user may have at most 5 queued or running jobs at a time.

Implemented job types:

* **`full`** (Stage 6) runs the GIS pipeline on the city's ingested rasters and stores a new UHVI run:
  Landsat LST in °C (QA_PIXEL cloud mask), MODIS day/night LST (QC filtered), Sentinel-2 NDVI (SCL mask,
  water excluded), the WorldPop population grid and the WorldCover built-up share, all on one grid in the
  city's UTM zone. Parameters (all optional): `resolution_m` (100–2000, default 250), `weights`,
  `model_version` (default `uhvi-0.2`), `hotspot_k` (default 1.0, hotspot = LST > mean + k·σ),
  `ndvi_threshold` (default 0.3). `result_summary` lists scene counts, the population check
  (`total_ratio`), UHVI class counts and the `exports`. Method: [methodology.md](methodology.md).

  ```bash
  curl -X POST localhost:8000/api/analysis/run -H "Authorization: Bearer $TOKEN" -H "content-type: application/json" \
    -d '{"city_id": 835, "job_type": "full", "parameters": {"resolution_m": 250}}'
  curl -OJ -H "Authorization: Bearer $TOKEN" localhost:8000/api/analysis/jobs/<id>/files/uhvi.tif
  ```
  Stage 7 adds `classification_method` (`equal_interval`, `quantile`, `jenks`) and an optional weight `S`
  (social sensitivity; it needs an imported indicator, see below).
* **`sensitivity`** (Stage 7) tests the city's latest UHVI run (or `run_job_id`) against its weights:
  `draws` Monte Carlo weight vectors (default 500, Dirichlet `concentration` 50) plus ±`delta` (0.1) per
  weight. It stores `class_stability` (0–1) on every cell of that run. `result_summary` holds the mean
  stability, the share of robust cells, Spearman ρ, the High/Very High retention, and the
  `one_at_a_time` table with the `most_influential` weight.
* **`ingest_*`** (Stage 5) fetch open data; see [data-sources.md](data-sources.md). `ingest_satellite` with
  `scene_ids` (and exactly one dataset) downloads those scenes only; stored ones are skipped.
* **Scene choice:** `full` accepts `scene_ids` to analyse only those stored scenes. A product with none of
  its scenes listed keeps all of them, so choosing Landsat days does not drop Sentinel-2.
* **`vulnerability`** recomputes the UHVI from the city's stored component scores (H, P, G, B, S) with the
  weights and `classification_method` you supply (weights non-negative, summing to 1). Use it to compare weightings (sensitivity analysis). A unit with
  a missing component gets `null`, not a partial score.

`/cities/{id}/vulnerability` features also carry `social_score`, `dominant_component` (the component
contributing most) and `class_stability`. Its `metadata` carries `classification_method`,
`class_breaks` and `sensitivity_tested`.

The city endpoints (`/statistics`, `/vulnerability`, `/population`) prefer real results over sample
ones whenever both exist, so sample data never hides a real analysis.

## Production notes

* Run several API replicas behind a reverse proxy, and put rate limits there too. The built-in limiter is per process.
* Run workers as separate processes (`python -m app.worker`) with `GEOHEAT_WORKER_IN_PROCESS=false`.
* Store reports in object storage. Stage 3 writes them to `GEOHEAT_REPORT_STORAGE_DIR` and serves them only through the authenticated download endpoint.


## Reports (Stage 9)

`POST /api/reports/generate` (logged in) builds the report synchronously and returns its record.

| Field | Values |
|---|---|
| `report_type` | `city_summary` (findings, maps, charts, indicators, scenes) · `action_plan` (priority zones, measures) · `city_comparison` (needs `compare_city_ids`, up to five) |
| `format` | `pdf` (ReportLab with matplotlib figures and an embedded DejaVu Sans font) or `json` (the same data) |

Download the file with `GET /api/reports/{id}/download`. Reports are private to their author, and admins
see all of them.
