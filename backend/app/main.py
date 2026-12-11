"""GeoHeat Intelligence API entry point.

Run:  uvicorn app.main:app --reload        (docs at http://localhost:8000/docs)
"""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.middleware import configure_logging, install_middleware
from app.db.session import get_db

settings = get_settings()
configure_logging(settings.log_level)

DESCRIPTION = """
Urban heat, vegetation, population exposure and heat-vulnerability analysis for cities worldwide.

**Authentication** – register at `POST /api/auth/register`, then click **Authorize** and log in with
your e-mail and password. Reading public data needs no account; writing needs a role:

| Role | Can |
|---|---|
| *anonymous* | read countries, cities, datasets, results, public projects |
| **viewer** | + generate reports, view own jobs |
| **analyst** | + create projects, upload areas, run analyses |
| **admin** | + manage users and the dataset catalogue, see everything |

**Conventions** – coordinates are WGS 84 lon/lat (EPSG:4326); spatial responses are GeoJSON
FeatureCollections with a `metadata` member; lists are paginated with `limit`/`offset`; missing data is
`null`, never `0`; rows from synthetic development data carry `is_sample: true`.
Errors use `{"error": {"code", "message", "details", "request_id"}}`.
"""

TAGS = [
    {"name": "auth", "description": "Registration, login (JWT bearer), current user"},
    {"name": "places", "description": "Countries and cities (Natural Earth): list, fuzzy search, compare"},
    {"name": "city results", "description": "Heat, vegetation, population, UHVI and green-space results"},
    {"name": "datasets", "description": "Catalogue of input datasets with licences"},
    {"name": "projects", "description": "User workspaces with uploaded analysis areas"},
    {"name": "analysis", "description": "Background analysis jobs"},
    {"name": "reports", "description": "PDF / JSON reports"},
    {"name": "users (admin)", "description": "User and role management"},
    {"name": "system", "description": "Health and readiness"},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    threads = []
    if settings.worker_in_process and settings.environment != "test":
        from app.worker.history_updater import HistoryUpdater
        from app.worker.runner import WorkerThread

        threads.append(WorkerThread(settings.worker_poll_seconds))
        if settings.history_auto_update:
            threads.append(HistoryUpdater())
        for t in threads:
            t.start()
    yield
    for t in threads:
        t.stop()


app = FastAPI(
    title="GeoHeat Intelligence API",
    version=__version__,
    description=DESCRIPTION,
    openapi_tags=TAGS,
    lifespan=lifespan,
    swagger_ui_parameters={"persistAuthorization": True, "displayRequestDuration": True},
)

install_middleware(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Location", "Retry-After"],
)
register_error_handlers(app)
app.include_router(api_router)


@app.get("/api/health", tags=["system"])
def health(db: Session = Depends(get_db)) -> dict:
    """Liveness + database/PostGIS readiness + job queue depth."""
    try:
        postgis = db.execute(text("SELECT postgis_lib_version()")).scalar_one()
        revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
        queued = db.execute(text("SELECT count(*) FROM analysis_jobs WHERE status = 'queued'")).scalar_one()
        db_status = "ok"
    except Exception as exc:  # report, don't crash, so orchestration sees 'degraded'
        postgis, revision, queued, db_status = None, None, None, f"error: {exc.__class__.__name__}"
    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "version": __version__,
        "environment": settings.environment,
        "database": db_status,
        "postgis_version": postgis,
        "schema_revision": revision,
        "jobs_queued": queued,
    }
