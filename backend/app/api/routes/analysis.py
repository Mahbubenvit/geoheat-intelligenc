"""Analysis jobs: submit (202 Accepted), poll status, fetch results, cancel."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.api.deps import AnalystUser, CurrentUser, DbSession, Pagination
from app.api.routes.projects import _is_admin, get_project
from app.api.routes.results import city_vulnerability
from app.core.errors import AppError, not_found
from app.gis import storage, uhvi
from app.models import AnalysisJob, User
from app.schemas.common import FeatureCollection, Page
from app.schemas.domain import AnalysisRunRequest, JobOut, UHVIModelOut
from app.services.places import ensure_city

router = APIRouter(prefix="/analysis", tags=["analysis"])


def _get_job(db, job_id: int, user: User) -> AnalysisJob:
    job = db.get(AnalysisJob, job_id)
    # Users see their own jobs; admins see all. 404 avoids leaking others' job ids.
    if job is None or not (_is_admin(user) or job.requested_by == user.id):
        raise not_found("Job", job_id)
    return job


@router.post("/run", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def run_analysis(body: AnalysisRunRequest, user: AnalystUser, db: DbSession, response: Response):
    """Queue an analysis job and return immediately. Poll
    `GET /api/analysis/jobs/{id}` (see the `Location` header) until `status` is
    `succeeded` or `failed`.

    * **full** runs the GIS pipeline on the city's ingested rasters: Landsat LST (°C,
      cloud-masked), MODIS day/night LST, Sentinel-2 NDVI, WorldPop population grid,
      WorldCover built-up share → UHVI per grid cell, plus GeoTIFF/GeoJSON exports
      (`result_summary.exports`, downloadable from `/jobs/{id}/files/{name}`).
    * **sensitivity** tests the latest UHVI run against its weights (Monte Carlo draws
      plus ±delta per weight) and stores each unit's `class_stability`.
    * **vulnerability** recomputes the UHVI from stored component scores with your
      weights (they must sum to 1), so different weightings can be compared.
    * **ingest_boundary / ingest_green_spaces / ingest_satellite / ingest_population /
      ingest_all** fetch open data for the city (OSM, Landsat, Sentinel-2, MODIS,
      ESA WorldCover, WorldPop), clip it to the boundary and register it with
      provenance. Progress lines appear in `result_summary.progress` while running.
    """
    ensure_city(db, body.city_id)
    if body.project_id is not None:
        project = get_project(db, body.project_id, user, write=True)
        if project.city_id != body.city_id:
            raise AppError(422, "city_mismatch", "project_id belongs to a different city")
    active = db.scalar(select(func.count()).where(
        AnalysisJob.requested_by == user.id, AnalysisJob.status.in_(("queued", "running"))))
    if active >= 5:
        raise AppError(429, "too_many_active_jobs", "You already have 5 queued/running jobs; wait for them to finish")
    job = AnalysisJob(city_id=body.city_id, project_id=body.project_id, requested_by=user.id,
                      job_type=body.job_type, status="queued",
                      parameters=body.parameters.model_dump(mode="json"))
    db.add(job)
    db.commit()
    db.refresh(job)
    response.headers["Location"] = f"/api/analysis/jobs/{job.id}"
    return job


@router.get("/uhvi-model", response_model=UHVIModelOut)
def uhvi_model():
    """Components, default weights, named presets and classification methods of the UHVI."""
    return UHVIModelOut(
        components=uhvi.COMPONENT_NAMES, default_weights=uhvi.DEFAULT_WEIGHTS, presets=uhvi.PRESETS,
        classification_methods=list(uhvi.CLASSIFICATION_METHODS), classes=list(uhvi.CLASSES),
        equal_interval_breaks=list(uhvi.EQUAL_INTERVAL_BREAKS),
        caveat="Initial, unvalidated weighting of within-city relative scores; presets are starting points, "
               "not calibrated models. Use a sensitivity job to see how much the map depends on them.")


@router.get("/jobs", response_model=Page[JobOut])
def list_jobs(
    user: CurrentUser, db: DbSession, page: Pagination,
    status_: Annotated[Literal["queued", "running", "succeeded", "failed", "cancelled"] | None,
                       Query(alias="status")] = None,
    city_id: Annotated[int | None, Query(gt=0)] = None,
    project_id: Annotated[int | None, Query(gt=0)] = None,
):
    stmt = select(AnalysisJob)
    if not _is_admin(user):
        stmt = stmt.where(AnalysisJob.requested_by == user.id)
    if status_:
        stmt = stmt.where(AnalysisJob.status == status_)
    if city_id:
        stmt = stmt.where(AnalysisJob.city_id == city_id)
    if project_id:
        stmt = stmt.where(AnalysisJob.project_id == project_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(AnalysisJob.created_at.desc(), AnalysisJob.id.desc())
                       .limit(page.limit).offset(page.offset)).all()
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, user: CurrentUser, db: DbSession):
    return _get_job(db, job_id, user)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: int, user: CurrentUser, db: DbSession):
    """Cancel a job that has not started yet. Running jobs cannot be interrupted."""
    job = _get_job(db, job_id, user)
    # Conditional update so a worker that claims the job concurrently wins cleanly.
    updated = db.execute(
        AnalysisJob.__table__.update()
        .where(AnalysisJob.id == job.id, AnalysisJob.status == "queued")
        .values(status="cancelled", completed_at=datetime.now(UTC))
    ).rowcount
    db.commit()
    db.refresh(job)
    if not updated:
        raise AppError(409, "not_cancellable", f"Job is '{job.status}'; only queued jobs can be cancelled")
    return job


@router.get("/jobs/{job_id}/results", response_model=FeatureCollection)
def job_results(
    job_id: int, user: CurrentUser, db: DbSession,
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000, offset: Annotated[int, Query(ge=0)] = 0,
):
    """The GeoJSON output of a succeeded job."""
    job = _get_job(db, job_id, user)
    if job.job_type not in ("vulnerability", "full"):
        raise AppError(409, "no_spatial_results",
                       "Ingestion jobs report in result_summary; their data appears in the city endpoints")
    if job.status != "succeeded":
        raise AppError(409, "job_not_finished", f"Job is '{job.status}'", details={"error_message": job.error_message})
    return city_vulnerability(job.city_id, db, job_id=job.id, classification=None, min_uhvi=None,
                              bbox=None, limit=limit, offset=offset)


@router.get("/jobs/{job_id}/files/{name}", response_class=FileResponse,
            responses={200: {"content": {"image/tiff": {}, "application/geo+json": {}}}})
def job_file(job_id: int, name: str, user: CurrentUser, db: DbSession):
    """Download an export of a succeeded `full` job: a Cloud-Optimised GeoTIFF
    (`uhvi.tif`, `lst_day_c.tif`, `ndvi.tif`, `population.tif`, `builtup_pct.tif`,
    `score_h/p/g/b.tif`) or `cells.geojson`. Names are listed in
    `result_summary.exports`."""
    job = _get_job(db, job_id, user)
    exports = (job.result_summary or {}).get("exports") or {}
    if job.job_type != "full" or job.status != "succeeded" or name not in exports:
        raise not_found("Export", name)
    try:
        path = storage.from_url(exports[name])
    except NotImplementedError as exc:
        raise AppError(501, "storage_not_supported", str(exc)) from exc
    if not path.is_file():
        raise AppError(410, "export_missing", "The export file no longer exists on the server; re-run the analysis")
    media = "application/geo+json" if name.endswith(".geojson") else "image/tiff"
    return FileResponse(path, media_type=media, filename=f"city{job.city_id}-job{job.id}-{name}")
