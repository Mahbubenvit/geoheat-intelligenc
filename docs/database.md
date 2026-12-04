# Database

PostgreSQL 15+ with PostGIS 3.3+ and `pg_trgm`. `pgvector` is enabled automatically when it is available (for example on Supabase), but nothing depends on it yet.

| Artefact | Location |
|---|---|
| PostGIS init script | `backend/db/init/01_extensions.sql` |
| Alembic migrations (source of truth) | `backend/alembic/versions/` |
| Complete SQL schema (generated) | `backend/db/schema.sql`, regenerate with `scripts/dump_schema.sh` |
| ORM models | `backend/app/models/` |
| Seed | `backend/scripts/seed.py`, `scripts/sample_data.py` |
| Tests | `backend/tests/test_database.py` |

## ER diagram

```mermaid
erDiagram
    countries ||--o{ cities : contains
    cities ||--o{ analysis_areas : "divided into"
    cities ||--o{ satellite_observations : "observed by"
    cities ||--o{ temperature_statistics : has
    cities ||--o{ vegetation_statistics : has
    cities ||--o{ population_grids : has
    cities ||--o{ green_spaces : has
    cities ||--o{ vulnerability_results : has
    cities ||--o{ analysis_jobs : "processed by"
    cities ||--o{ reports : "reported in"
    satellite_observations ||--o{ temperature_statistics : "derived into"
    satellite_observations ||--o{ vegetation_statistics : "derived into"
    data_sources |o--o{ satellite_observations : provides
    data_sources |o--o{ population_grids : provides
    data_sources |o--o{ green_spaces : provides
    analysis_areas |o--o{ vulnerability_results : aggregates
    analysis_jobs |o--o{ vulnerability_results : produced
    users |o--o{ analysis_jobs : requested
    users |o--o{ reports : owns
    users ||--o{ projects : owns
    cities ||--o{ projects : "studied in"
    projects |o--o{ analysis_areas : contains
    projects |o--o{ analysis_jobs : groups

    countries {
        int id PK
        char3 iso_code UK
        text name
        text continent
        MultiPolygon geometry
    }
    cities {
        int id PK
        int country_id FK
        text name
        text city_code UK
        bigint population
        float area_km2 "generated"
        MultiPolygon geometry "nullable"
        float latitude
        float longitude
        Point location "generated"
    }
    projects {
        int id PK
        int owner_id FK
        int city_id FK
        text name "unique per owner"
        text description
        bool is_public
        timestamptz updated_at
    }
    analysis_areas {
        int id PK
        int city_id FK
        int project_id FK "nullable"
        text name
        text area_type
        MultiPolygon boundary_geometry
        float area_km2 "generated"
    }
    satellite_observations {
        int id PK
        int city_id FK
        int data_source_id FK
        text satellite_name
        text sensor_name
        text product_type
        text scene_id
        date acquisition_date
        float cloud_percentage
        text raster_storage_url
        jsonb band_information
        float spatial_resolution
        jsonb metadata
        bool is_sample
    }
    temperature_statistics {
        int id PK
        int city_id FK
        int observation_id FK
        text time_of_day
        float mean_lst
        float min_lst
        float max_lst
        float median_lst
        float hotspot_area_km2
        float valid_pixel_fraction
        date observation_date
        MultiPolygon geometry
    }
    vegetation_statistics {
        int id PK
        int city_id FK
        int observation_id FK
        float mean_ndvi
        float vegetation_percentage
        float low_vegetation_area_km2
        MultiPolygon geometry
    }
    population_grids {
        int id PK
        int city_id FK
        text source
        int year
        float population_count "NULL = no-data"
        Polygon grid_geometry
    }
    vulnerability_results {
        int id PK
        int city_id FK
        int analysis_area_id FK
        float heat_score
        float population_score
        float vegetation_score
        float builtup_score
        float final_uhvi
        text classification
        text model_version
        jsonb weights
        MultiPolygon geometry
    }
    green_spaces {
        int id PK
        int city_id FK
        text name
        text green_space_type
        float area_m2 "generated"
        MultiPolygon geometry
        text source
    }
    analysis_jobs {
        int id PK
        int city_id FK
        int requested_by FK
        int project_id FK "nullable"
        text job_type
        text status
        timestamptz started_at
        timestamptz completed_at
        text error_message
        jsonb parameters
    }
    data_sources {
        int id PK
        text name UK
        text provider
        text dataset_name
        text license
        text documentation_url
        jsonb metadata
    }
    users {
        int id PK
        text name
        text email "unique, case-insensitive"
        text password_hash
        text role
    }
    reports {
        int id PK
        int user_id FK
        int city_id FK
        text title
        text report_type
        text file_url
    }
```

All 13 requested tables exist with the requested columns. Migration **0002** adds a 14th table,
`projects`: a user-owned workspace for one city. `analysis_areas.project_id` and
`analysis_jobs.project_id` link to it. Area names are unique per project, and unique per city for
system areas. Additions beyond the brief are listed below.

## Additions to the brief and why

| Column(s) | Purpose |
|---|---|
| `is_sample` (observations, statistics, grids, green spaces, UHVI) | Marks synthetic development rows so they can never pass as results. |
| `satellite_observations.product_type`, `scene_id`, `acquisition_end_date`, `footprint`, `data_source_id` | Separates day LST, night LST and NDVI. Makes ingestion idempotent (unique scene per city). Supports composites that cover a date range. Records provenance. |
| `temperature_statistics.time_of_day`, `baseline_lst` | Stores day and night LST separately. Stores the local baseline that anomalies are computed against. |
| `valid_pixel_fraction` | Cloud/no-data coverage behind each statistic (uncertainty). |
| `vegetation_statistics.observation_date`, `ndvi_vegetation_threshold` | Makes "vegetated %" reproducible. |
| `vulnerability_results.analysis_job_id` | Links each result to the run that produced it. |
| `cities.name_ascii`, `admin1_name`, `population_source`, `source`/`source_id`, `location` | Fuzzy search, disambiguation (there are many Springfields), population provenance, idempotent seeding, and a nearest-city point index. |
| `green_spaces.source_feature_id`, `is_public` | OSM id for deduplication. Accessibility analysis needs to know public vs private. |
| `analysis_areas.area_type`, `users.is_active`, `analysis_jobs.requested_by` / `result_summary`, `reports.parameters` | Operational needs. |

## Conventions

* **CRS.** Every geometry is `geometry(<type>, 4326)` and the typmod rejects other SRIDs. Area columns are *generated* from `ST_Area(geom::geography)`, which is ellipsoidal, accurate and never stale.
* **Indexes.**
  * GiST on all 10 geometry columns.
  * B-tree on `(city_id, date)` for each time series, plus every FK column.
  * GIN trigram on `lower(name_ascii)` for city search.
  * A partial index on active jobs.
* **Cascades.**
  * Deleting a city deletes all its derived data.
  * Deleting an observation deletes the statistics derived from it.
  * Deleting a data source or user sets references to NULL.
  * A country cannot be deleted while it still has cities (`RESTRICT`).
* **Constraint names** follow `ck_<table>_<rule>`, `fk_<table>_<col>_<ref>`, `uq_…`, `ix_…`. The API can map violations back to fields.
* **Key CHECK rules.**
  * Geometry validity (`ST_IsValid`).
  * LST within −90…100 °C, which catches unconverted Kelvin values.
  * NDVI in [−1, 1].
  * Scores and UHVI in 0–100.
  * UHVI classification is present *only if* the score is (no "Very Low" for no-data).
  * `weights` must contain the keys H, P, G and B.
  * `password_hash` must look like argon2id/bcrypt, so plaintext is rejected.
  * Failed jobs must carry an error message.

## Seed data

`python -m scripts.seed` loads **real** reference data only:

* **9 `data_sources`.** Licence and documentation for each dataset.
* **242 countries.** Natural Earth 1:50m, public domain.
* **7,342 cities.** Natural Earth 1:10m populated places: coordinates and `pop_max`, an agglomeration estimate rather than a census count.
  * City boundaries are left NULL. They will be fetched from OSM in Stage 5.
  * Natural Earth's two layers disagree on a few country codes (e.g. South Sudan). For those 18 places the country is matched by spatial join.
  * Some coastal city points fall just outside the generalised 1:50m coastline (New York, for example). They are still linked to the correct country by code.

`--with-sample-analysis` adds a **synthetic** 5×5 km UHVI grid and heat/NDVI statistics for Dresden. They are flagged `is_sample` and labelled SAMPLE. `--purge-sample` removes them.

## Commands

```bash
cd backend
alembic upgrade head                      # apply migrations
alembic downgrade -1                      # roll back one
alembic revision --autogenerate -m "…"    # after changing models; review the file!
alembic check                             # fails if models and migrations drift
python -m scripts.seed [--with-sample-analysis | --purge-sample]
DB_URL=postgresql://… scripts/dump_schema.sh   # regenerate db/schema.sql
pytest                                    # runs against GEOHEAT_TEST_DATABASE_URL
```

## Managed PostgreSQL (Supabase)

1. Enable `postgis` and `pg_trgm` under Database → Extensions. Alternatively, let migration 0001 enable them if the role is allowed to.
2. Set `GEOHEAT_DATABASE_URL=postgresql+psycopg://postgres.<ref>:<pw>@<host>:5432/postgres?sslmode=require`. Use the session pooler or a direct connection; transaction pooling breaks Alembic.
3. Run `alembic upgrade head`, then `python -m scripts.seed`.


## Later migrations

| Revision | Stage | Change |
|---|---|---|
| 0003 | 5 | ingestion job types |
| 0004 | 7 | `vulnerability_results`: `social_score`, `classification_method`, `class_breaks`, `class_stability`; job type `sensitivity`; product type `SOCIAL` |
| 0005 | 8 | `vulnerability_results`: per-cell inputs `lst_day_c`, `ndvi`, `population_count`, `builtup_pct`, `social_value` (NULL = no data) |
