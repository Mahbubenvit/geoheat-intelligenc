"""Per-city analysis results. Tabular statistics are paginated JSON; spatial
results are GeoJSON FeatureCollections whose ``metadata`` carries pagination,
provenance and the ``is_sample`` flag."""

import tempfile
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import and_, func, select

from app.api.deps import AnalystUser, DbSession, Pagination
from app.api.routes.places import BBoxQuery, _bbox
from app.core.config import get_settings
from app.core.errors import AppError
from app.gis import uhvi
from app.models import (
    DataSource,
    GreenSpace,
    PopulationGrid,
    SatelliteObservation,
    TemperatureStatistics,
    VegetationStatistics,
    VulnerabilityResult,
)
from app.schemas.common import Feature, FeatureCollection, Page
from app.schemas.domain import (
    CityDashboard,
    CityStatistics,
    HistoryPass,
    LstModelReport,
    ObservationOut,
    Provenance,
    SceneList,
    ScenePass,
    SocialIndicatorOut,
    TemperatureStatOut,
    VegetationStatOut,
)
from app.services import stats
from app.services.geo import geojson_expr, load_geojson
from app.services.places import ensure_city

router = APIRouter(prefix="/cities/{city_id}", tags=["city results"])

FeatureLimit = Annotated[int, Query(ge=1, le=5000, description="Max features per page")]
UHVIClass = Literal["Very Low", "Low", "Moderate", "High", "Very High"]


def _date_range(stmt, col, date_from: date | None, date_to: date | None):
    if date_from and date_to and date_from > date_to:
        raise AppError(422, "invalid_date_range", "date_from must be on or before date_to")
    if date_from:
        stmt = stmt.where(col >= date_from)
    if date_to:
        stmt = stmt.where(col <= date_to)
    return stmt


def _provenance(o: SatelliteObservation) -> Provenance:
    return Provenance(observation_id=o.id, satellite=o.satellite_name, sensor=o.sensor_name,
                      source_dataset=o.source_dataset, scene_id=o.scene_id,
                      acquisition_date=o.acquisition_date, spatial_resolution_m=o.spatial_resolution,
                      cloud_percentage=o.cloud_percentage)


def _count(db, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))


# ----------------------------------------------------------------------------- tabular
@router.get("/heat", response_model=Page[TemperatureStatOut])
def city_heat(
    city_id: int, db: DbSession, page: Pagination,
    time_of_day: Literal["day", "night"] | None = None,
    date_from: date | None = None, date_to: date | None = None,
):
    """Land Surface Temperature statistics (°C), newest first. LST is the radiative
    temperature of the ground/roof surface measured by thermal sensors (Landsat
    TIRS, MODIS) – it is typically much higher than air temperature on sunny days."""
    ensure_city(db, city_id)
    stmt = (select(TemperatureStatistics, SatelliteObservation)
            .join(SatelliteObservation, SatelliteObservation.id == TemperatureStatistics.observation_id)
            .where(TemperatureStatistics.city_id == city_id))
    if time_of_day:
        stmt = stmt.where(TemperatureStatistics.time_of_day == time_of_day)
    stmt = _date_range(stmt, TemperatureStatistics.observation_date, date_from, date_to)
    total = _count(db, stmt)
    rows = db.execute(stmt.order_by(TemperatureStatistics.observation_date.desc(), TemperatureStatistics.id.desc())
                      .limit(page.limit).offset(page.offset)).all()
    items = []
    for t, o in rows:
        anomaly = t.mean_lst - t.baseline_lst if t.mean_lst is not None and t.baseline_lst is not None else None
        items.append(TemperatureStatOut(
            id=t.id, time_of_day=t.time_of_day, observation_date=t.observation_date,
            mean_lst_c=t.mean_lst, min_lst_c=t.min_lst, max_lst_c=t.max_lst, median_lst_c=t.median_lst,
            baseline_lst_c=t.baseline_lst, anomaly_c=None if anomaly is None else round(anomaly, 3),
            hotspot_area_km2=t.hotspot_area_km2, valid_pixel_fraction=t.valid_pixel_fraction,
            is_sample=t.is_sample, provenance=_provenance(o)))
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/vegetation", response_model=Page[VegetationStatOut])
def city_vegetation(
    city_id: int, db: DbSession, page: Pagination,
    date_from: date | None = None, date_to: date | None = None,
):
    """NDVI statistics from optical surface reflectance (Sentinel-2 L2A B08/B04 or Landsat)."""
    ensure_city(db, city_id)
    stmt = (select(VegetationStatistics, SatelliteObservation)
            .join(SatelliteObservation, SatelliteObservation.id == VegetationStatistics.observation_id)
            .where(VegetationStatistics.city_id == city_id))
    stmt = _date_range(stmt, VegetationStatistics.observation_date, date_from, date_to)
    total = _count(db, stmt)
    rows = db.execute(stmt.order_by(VegetationStatistics.observation_date.desc(), VegetationStatistics.id.desc())
                      .limit(page.limit).offset(page.offset)).all()
    items = [VegetationStatOut(
        id=v.id, observation_date=v.observation_date, mean_ndvi=v.mean_ndvi,
        vegetation_percentage=v.vegetation_percentage, ndvi_vegetation_threshold=v.ndvi_vegetation_threshold,
        low_vegetation_area_km2=v.low_vegetation_area_km2, valid_pixel_fraction=v.valid_pixel_fraction,
        is_sample=v.is_sample, provenance=_provenance(o)) for v, o in rows]
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/observations", response_model=Page[ObservationOut])
def city_observations(
    city_id: int, db: DbSession, page: Pagination,
    product_type: Literal["LST_DAY", "LST_NIGHT", "LST", "NDVI", "SURFACE_REFLECTANCE",
                          "LAND_COVER", "BUILT_UP", "POPULATION"] | None = None,
    max_cloud: Annotated[float | None, Query(ge=0, le=100)] = None,
    date_from: date | None = None, date_to: date | None = None,
):
    """Satellite products (scenes/composites) registered for the city: the
    datasets behind every statistic, with dates, cloud cover and raster location."""
    ensure_city(db, city_id)
    stmt = (select(SatelliteObservation, DataSource.name.label("ds"))
            .outerjoin(DataSource, DataSource.id == SatelliteObservation.data_source_id)
            .where(SatelliteObservation.city_id == city_id))
    if product_type:
        stmt = stmt.where(SatelliteObservation.product_type == product_type)
    if max_cloud is not None:
        stmt = stmt.where(SatelliteObservation.cloud_percentage <= max_cloud)
    stmt = _date_range(stmt, SatelliteObservation.acquisition_date, date_from, date_to)
    total = _count(db, stmt)
    rows = db.execute(stmt.order_by(SatelliteObservation.acquisition_date.desc(), SatelliteObservation.id.desc())
                      .limit(page.limit).offset(page.offset)).all()
    items = [ObservationOut.model_validate(o).model_copy(update={"data_source": ds}) for o, ds in rows]
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/dashboard", response_model=CityDashboard)
def city_dashboard(city_id: int, db: DbSession):
    """Chart-ready data for the city dashboard: LST/NDVI/UHVI distributions, the
    LST–NDVI relationship, LST by built-up share, population and area per UHVI
    class with each component's contribution, main drivers, the top hotspot
    cells and the per-scene time series. From the latest run (real data first)."""
    from app.services.dashboard import city_dashboard as build

    return build(db, city_id)


@router.get("/history", response_model=list[HistoryPass])
def city_history(city_id: int, db: DbSession):
    """Year-round temperature and NDVI per satellite pass, newest first, filled in with
    `python -m scripts.backfill`. Separate from the analysis behind the maps."""
    from app.services import history

    city = ensure_city(db, city_id)
    rows = history.read(city.city_code)
    return [r for r in reversed(rows) if r["usable"]]


@router.get("/ai-model", response_model=LstModelReport | None)
def city_ai_model(city_id: int, db: DbSession):
    """Saved report of the surface-temperature model: accuracy on unseen blocks of the city,
    input influence and held-out predictions per cell. `null` until trained with
    `python -m scripts.train_lst_model`."""
    from app.services.lst_model import load_report

    ensure_city(db, city_id)
    return load_report(db, city_id)


@router.get("/priority-zones")
def priority_zones(city_id: int, db: DbSession,
                   top_percent: Annotated[float, Query(gt=0, le=50, description="Top share of cells by UHVI")] = 10,
                   by_class: Annotated[bool, Query(description="Use High/Very High classes instead")] = False,
                   min_cells: Annotated[int, Query(ge=1, le=50)] = 2,
                   limit: Annotated[int, Query(ge=1, le=100)] = 20):
    """Climate Action Planner: contiguous zones of the most vulnerable cells (top 10 % by
    UHVI by default) of the latest run,
    ranked by vulnerability-weighted residents, each with its main driver and typical
    measures to examine (GeoJSON FeatureCollection with `metadata`)."""
    from app.services.planner import priority_zones as build

    return build(db, city_id, top_percent=None if by_class else top_percent, min_cells=min_cells, limit=limit)


@router.get("/export", response_class=FileResponse,
            responses={200: {"content": {"application/zip": {}, "application/geo+json": {}, "text/csv": {},
                                         "application/geopackage+sqlite3": {}}}})
def export_city(city_id: int, db: DbSession,
                format: Annotated[Literal["bundle", "gpkg", "geojson", "csv"], Query()] = "bundle",
                layer: Annotated[Literal["cells", "zones"], Query()] = "cells"):
    """Download the latest results (real first).

    * `bundle` – ZIP: GeoPackage (cells, priority zones, boundary, green spaces), CSV tables,
      the run's GeoTIFFs, `metadata.json` and a README with caveats and licences.
    * `gpkg` / `geojson` / `csv` – one layer (`cells` or `zones`)."""
    import tempfile

    from starlette.background import BackgroundTask

    from app.services import exports

    city = ensure_city(db, city_id)
    tmp = Path(tempfile.mkdtemp(prefix="geoheat-export-"))
    cleanup = BackgroundTask(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
    stem = f"geoheat-{city.city_code.lower()}"
    if format == "bundle":
        try:
            exports.build_bundle(db, city_id, tmp / f"{stem}.zip")
        except LookupError as exc:
            raise AppError(404, "no_results", str(exc)) from exc
        return FileResponse(tmp / f"{stem}.zip", media_type="application/zip", filename=f"{stem}.zip",
                            background=cleanup)
    gdf = exports.cells_frame(db, city_id) if layer == "cells" else exports.zones_frame(db, city_id)
    if gdf.empty:
        raise AppError(404, "no_results", "No results for this city yet – run the analysis first")
    name = f"{stem}-{layer}"
    if format == "csv":
        path = tmp / f"{name}.csv"
        if layer == "cells":
            path.write_text(exports.cells_csv(gdf), encoding="utf-8")
        else:
            gdf.drop(columns="geometry").to_csv(path, index=False)
        media = "text/csv"
    elif format == "geojson":
        path = tmp / f"{name}.geojson"
        gdf.to_file(path, driver="GeoJSON")
        media = "application/geo+json"
    else:
        path = tmp / f"{name}.gpkg"
        gdf.to_file(path, layer=layer, driver="GPKG")
        media = "application/geopackage+sqlite3"
    return FileResponse(path, media_type=media, filename=path.name, background=cleanup)


@router.get("/statistics", response_model=CityStatistics)
def city_statistics(city_id: int, db: DbSession):
    """Dashboard summary: latest heat (day/night), vegetation, population exposure,
    UHVI and green space, each with its date and source. Missing components are
    null with an explanatory note."""
    return stats.city_statistics(db, city_id)


# ----------------------------------------------------------------------------- GeoJSON
@router.get("/population", response_model=FeatureCollection)
def city_population(
    city_id: int, db: DbSession,
    year: Annotated[int | None, Query(ge=1975, le=2100)] = None,
    source: Annotated[str | None, Query(max_length=120)] = None,
    bbox: BBoxQuery = None,
    limit: FeatureLimit = 1000, offset: Annotated[int, Query(ge=0)] = 0,
):
    """Gridded population as GeoJSON polygons. Defaults to the latest real year/source
    (sample data only if nothing real exists).
    `population_count: null` means no-data, distinct from 0 (uninhabited)."""
    ensure_city(db, city_id)
    if year is None or source is None:
        latest = db.execute(
            select(PopulationGrid.source, PopulationGrid.year).where(PopulationGrid.city_id == city_id)
            .where(*( [PopulationGrid.year == year] if year else []))
            .where(*( [PopulationGrid.source == source] if source else []))
            .order_by(PopulationGrid.is_sample, PopulationGrid.year.desc(), PopulationGrid.source).limit(1)
        ).one_or_none()
        if latest is None:
            return FeatureCollection(features=[], metadata={"total": 0, "message": "No population data for this city"})
        source, year = latest.source, latest.year
    stmt = (select(PopulationGrid, geojson_expr(PopulationGrid.grid_geometry).label("gj"))
            .where(PopulationGrid.city_id == city_id, PopulationGrid.source == source, PopulationGrid.year == year))
    if (b := _bbox(bbox)) is not None:
        stmt = stmt.where(PopulationGrid.grid_geometry.op("&&")(func.ST_MakeEnvelope(*b, 4326)))
    total = _count(db, stmt)
    rows = db.execute(stmt.order_by(PopulationGrid.id).limit(limit).offset(offset)).all()
    feats = [Feature(id=p.id, geometry=load_geojson(gj), properties={
        "population_count": p.population_count, "cell_resolution_m": p.cell_resolution_m,
        "is_sample": p.is_sample}) for p, gj in rows]
    return FeatureCollection(features=feats, metadata={
        "total": total, "limit": limit, "offset": offset, "source": source, "year": year,
        "is_sample": any(p.is_sample for p, _ in rows), "crs": "EPSG:4326"})


@router.get("/vulnerability", response_model=FeatureCollection)
def city_vulnerability(
    city_id: int, db: DbSession,
    job_id: Annotated[int | None, Query(gt=0, description="A specific analysis run; default latest")] = None,
    classification: Annotated[list[UHVIClass] | None, Query()] = None,
    min_uhvi: Annotated[float | None, Query(ge=0, le=100)] = None,
    bbox: BBoxQuery = None,
    limit: FeatureLimit = 1000, offset: Annotated[int, Query(ge=0)] = 0,
):
    """UHVI units (grid cells / areas) as GeoJSON with component scores, class,
    weights and model version. Units with missing inputs have `final_uhvi: null`
    and `classification: null`."""
    ensure_city(db, city_id)
    V = VulnerabilityResult
    if job_id is not None:
        run_filter = V.analysis_job_id == job_id
    else:
        # Latest run, preferring real results over sample ones.
        latest = db.scalar(select(V.analysis_date).where(V.city_id == city_id)
                           .order_by(V.is_sample, V.analysis_date.desc()).limit(1))
        if latest is None:
            return FeatureCollection(features=[], metadata={"total": 0, "message": "No UHVI results for this city"})
        run_filter = V.analysis_date == latest
    stmt = select(V, geojson_expr(V.geometry).label("gj")).where(and_(V.city_id == city_id, run_filter))
    if classification:
        stmt = stmt.where(V.classification.in_(classification))
    if min_uhvi is not None:
        stmt = stmt.where(V.final_uhvi >= min_uhvi)
    if (b := _bbox(bbox)) is not None:
        stmt = stmt.where(V.geometry.op("&&")(func.ST_MakeEnvelope(*b, 4326)))
    total = _count(db, stmt)
    rows = db.execute(stmt.order_by(V.id).limit(limit).offset(offset)).all()
    def props(v: VulnerabilityResult) -> dict:
        scores = {"H": v.heat_score, "P": v.population_score, "G": v.vegetation_score, "B": v.builtup_score,
                  "S": v.social_score}
        return {"heat_score": v.heat_score, "population_score": v.population_score,
                "vegetation_score": v.vegetation_score, "builtup_score": v.builtup_score,
                "social_score": v.social_score, "final_uhvi": v.final_uhvi, "classification": v.classification,
                "dominant_component": uhvi.dominant_component(scores, v.weights) if v.final_uhvi is not None else None,
                "class_stability": v.class_stability, "analysis_area_id": v.analysis_area_id,
                "is_sample": v.is_sample}

    feats = [Feature(id=v.id, geometry=load_geojson(gj), properties=props(v)) for v, gj in rows]
    first = rows[0][0] if rows else None
    return FeatureCollection(features=feats, metadata={
        "total": total, "limit": limit, "offset": offset, "crs": "EPSG:4326",
        "model_version": first.model_version if first else None,
        "weights": first.weights if first else None,
        "classification_method": first.classification_method if first else None,
        "class_breaks": first.class_breaks if first else None,
        "sensitivity_tested": first.class_stability is not None if first else False,
        "analysis_date": first.analysis_date.isoformat() if first else None,
        "analysis_job_id": first.analysis_job_id if first else job_id,
        "is_sample": any(v.is_sample for v, _ in rows),
        "formula": "UHVI = w_H·H + w_P·P + w_G·G + w_B·B + w_S·S (components 0–100)",
        "caveat": "Initial conceptual weighting; not a validated model."})


@router.get("/green-spaces", response_model=FeatureCollection)
def city_green_spaces(
    city_id: int, db: DbSession,
    green_space_type: Annotated[list[str] | None, Query(max_length=12)] = None,
    min_area_m2: Annotated[float | None, Query(ge=0)] = None,
    public_only: bool = False,
    bbox: BBoxQuery = None,
    limit: FeatureLimit = 1000, offset: Annotated[int, Query(ge=0)] = 0,
):
    """Parks, forests and other green spaces (OpenStreetMap / land cover) as GeoJSON."""
    ensure_city(db, city_id)
    G = GreenSpace
    stmt = select(G, geojson_expr(G.geometry).label("gj")).where(G.city_id == city_id)
    if green_space_type:
        stmt = stmt.where(G.green_space_type.in_(green_space_type))
    if min_area_m2 is not None:
        stmt = stmt.where(G.area_m2 >= min_area_m2)
    if public_only:
        stmt = stmt.where(G.is_public.is_(True))
    if (b := _bbox(bbox)) is not None:
        stmt = stmt.where(G.geometry.op("&&")(func.ST_MakeEnvelope(*b, 4326)))
    total = _count(db, stmt)
    rows = db.execute(stmt.order_by(G.area_m2.desc(), G.id).limit(limit).offset(offset)).all()
    feats = [Feature(id=g.id, geometry=load_geojson(gj), properties={
        "name": g.name, "green_space_type": g.green_space_type, "area_m2": round(g.area_m2, 1),
        "is_public": g.is_public, "source": g.source, "is_sample": g.is_sample}) for g, gj in rows]
    meta = {"total": total, "limit": limit, "offset": offset, "crs": "EPSG:4326",
            "is_sample": any(g.is_sample for g, _ in rows)}
    if total == 0:
        meta["message"] = "No green-space polygons loaded for this city yet"
    return FeatureCollection(features=feats, metadata=meta)


# ----------------------------------------------------------------------------- social indicator (Stage 7)
def _social_out(o: SatelliteObservation) -> SocialIndicatorOut:
    band = (o.band_information or {}).get("social", {})
    meta = o.metadata_ or {}
    return SocialIndicatorOut(
        observation_id=o.id, indicator=band.get("indicator") or o.sensor_name, source=o.source_dataset,
        year=meta.get("year"), license=meta.get("license"),
        higher_is_more_vulnerable=bool(band.get("higher_is_more_vulnerable", True)),
        input_kind=band.get("input_kind", "raster"), value_range=band.get("value_range") or [],
        valid_fraction=float(band.get("valid_fraction") or 0), imported_at=meta.get("ingested_at"))


@router.get("/social-indicator", response_model=SocialIndicatorOut | None)
def get_social_indicator(city_id: int, db: DbSession):
    """The imported social-sensitivity indicator for UHVI component S, or `null`."""
    ensure_city(db, city_id)
    o = db.scalars(select(SatelliteObservation).where(
        SatelliteObservation.city_id == city_id, SatelliteObservation.product_type == "SOCIAL",
        SatelliteObservation.is_sample.is_(False)).order_by(SatelliteObservation.id.desc()).limit(1)).first()
    return _social_out(o) if o else None


@router.post("/social-indicator", response_model=SocialIndicatorOut, status_code=201)
async def upload_social_indicator(
    city_id: int, user: AnalystUser, db: DbSession,
    file: Annotated[UploadFile, File(description="GeoTIFF, GeoPackage (.gpkg) or GeoJSON with the indicator")],
    name: Annotated[str, Form(min_length=2, max_length=120, description="e.g. 'Share of residents aged 65+'")],
    source: Annotated[str, Form(min_length=2, max_length=120, description="e.g. 'Zensus 2022, Destatis'")],
    attribute: Annotated[str | None, Form(max_length=80, description="Column with the value (polygon input)")] = None,
    year: Annotated[int | None, Form(ge=1950, le=2100)] = None,
    license: Annotated[str | None, Form(max_length=120)] = None,
    higher_is_more_vulnerable: Annotated[bool, Form()] = True,
):
    """Import a social-sensitivity indicator (a **rate or share**, not a count) for
    UHVI component S. It replaces the city's previous indicator; run a `full`
    analysis with a weight on S to use it."""
    from app.services import ingest

    ensure_city(db, city_id)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".tif", ".tiff", ".gpkg", ".geojson", ".json"}:
        raise AppError(415, "unsupported_file", "Upload a GeoTIFF, GeoPackage or GeoJSON file")
    limit = get_settings().max_social_upload_bytes
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"indicator{suffix}"
        size = 0
        with path.open("wb") as fh:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise AppError(413, "file_too_large", f"File exceeds {limit // (1024 * 1024)} MiB limit")
                fh.write(chunk)
        try:
            res = ingest.ingest_social(db, city_id, path=str(path), name=name, attribute=attribute, year=year,
                                       source=source, license=license,
                                       higher_is_more_vulnerable=higher_is_more_vulnerable)
        except ingest.IngestError as exc:
            db.rollback()
            raise AppError(422, "invalid_indicator", str(exc)) from exc
    return _social_out(db.get(SatelliteObservation, res["observation_id"]))


# ----------------------------------------------------------------------------- scene picker
@router.get("/scenes", response_model=SceneList)
def list_scenes(
    city_id: int, user: AnalystUser, db: DbSession,
    dataset: Annotated[Literal["landsat", "sentinel2", "modis"], Query()] = "landsat",
    start: Annotated[date | None, Query(description="Default: one year before end")] = None,
    end: Annotated[date | None, Query(description="Default: today")] = None,
):
    """Every satellite pass over the city in a period (live from the STAC catalogue),
    with cloud cover, city coverage and whether it is already downloaded – for the
    scene picker. Analysts only (it queries an external service)."""
    from datetime import UTC, datetime, timedelta

    from app.gis.sources import stac
    from app.gis.sources.http import SourceError
    from app.services import ingest

    ensure_city(db, city_id)
    end = end or datetime.now(UTC).date()
    start = start or end - timedelta(days=365)
    if start > end:
        raise AppError(422, "invalid_dates", "start must be on or before end")
    if (end - start).days > 400:
        raise AppError(422, "invalid_dates", "Choose a period of at most about one year")
    city = ingest._city(db, city_id)
    if city["geom"] is None:
        raise AppError(409, "no_boundary", "Fetch the city boundary first (Fetch open data)")
    spec = stac.DATASETS[dataset]
    sources = ingest.Sources()
    try:
        passes = stac.list_passes(sources.stac, spec, ingest._boundary(city), start=start, end=end)
    except SourceError as exc:
        raise AppError(502, "upstream_unavailable", f"The satellite catalogue could not be searched: {exc}") from exc
    finally:
        sources.http.close()
    have = set(db.scalars(select(SatelliteObservation.scene_id).where(
        SatelliteObservation.city_id == city_id, SatelliteObservation.source_dataset == spec.collection,
        SatelliteObservation.is_sample.is_(False))))
    return SceneList(dataset=dataset, collection=spec.collection, start=start, end=end,
                     passes=[ScenePass(**p, downloaded=p["id"] in have) for p in passes],
                     note="Cloud cover is for the whole scene; the city may be clearer or cloudier. "
                          "Clouds, shadows and haze are masked per pixel during analysis.")
