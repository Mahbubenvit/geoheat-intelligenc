"""Real data integration: fetch open data for a city and register it with provenance.

Steps (each usable alone, from the CLI or as a background job):

1. ``ingest_boundary``      – OSM administrative boundary (Nominatim) → cities.geometry
2. ``ingest_green_spaces``  – OSM parks/forests/… (Overpass) → green_spaces
3. ``ingest_satellite``     – Landsat / Sentinel-2 / MODIS / WorldCover scenes (STAC):
                              clipped to the boundary, stored as COGs → satellite_observations
4. ``ingest_population``    – WorldPop 100 m population raster → satellite_observations (POPULATION)

Nothing here computes indicators: LST, NDVI, population grids and the UHVI are
derived from these stored inputs by the processing pipeline (Stage 6).
"""

from __future__ import annotations

import json
import logging
import math
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from shapely import wkb
from shapely.geometry import MultiPolygon, mapping
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.gis import storage
from app.gis.raster import clip_to_cog
from app.gis.sources import nominatim, overpass, stac, worldpop
from app.gis.sources.http import ConfigurationError, SourceError, make_client
from app.services.geo import geodesic_area_km2

log = logging.getLogger("geoheat.ingest")

Progress = Callable[[str], None]
ALL_DATASETS = ("landsat", "sentinel2", "modis", "worldcover")


class IngestError(Exception):
    """Expected ingestion failure; the message is shown to the user."""


@dataclass
class Sources:
    """External services, injectable for tests."""

    http: httpx.Client = field(default_factory=make_client)
    _stac: stac.StacSearcher | None = None

    @property
    def stac(self) -> stac.StacSearcher:
        if self._stac is None:
            self._stac = stac.PlanetaryComputerSearcher(get_settings().stac_api_url)
        return self._stac

    def sign(self, href: str) -> str:
        return self.stac.sign(href)


# ----------------------------------------------------------------------------- helpers
def default_date_range(lat: float, today: date | None = None) -> tuple[date, date]:
    """The most recent complete hot season: Jun–Aug (north), Dec–Feb (south),
    the last 12 months in the tropics."""
    today = today or datetime.now(UTC).date()
    if abs(lat) < 23.5:
        return today - timedelta(days=365), today
    if lat >= 0:
        year = today.year if today >= date(today.year, 9, 1) else today.year - 1
        return date(year, 6, 1), date(year, 8, 31)
    year = today.year if today >= date(today.year, 3, 1) else today.year - 1
    end = date(year, 3, 1) - timedelta(days=1)
    return date(year - 1, 12, 1), end


def _city(db: Session, city_id: int):
    row = db.execute(text("""
        SELECT c.id, c.name, c.city_code, c.latitude, c.longitude, ST_AsBinary(c.geometry) AS geom,
               k.name AS country, k.iso_code
        FROM cities c JOIN countries k ON k.id = c.country_id WHERE c.id = :c"""), {"c": city_id}).mappings().one_or_none()
    if row is None:
        raise IngestError(f"City {city_id} not found")
    return row


def _boundary(city) -> MultiPolygon:
    if city["geom"] is None:
        raise IngestError(f"{city['name']} has no boundary yet – run the boundary step first")
    geom = wkb.loads(bytes(city["geom"]))
    return geom if isinstance(geom, MultiPolygon) else MultiPolygon([geom])


def _data_source_id(db: Session, name: str) -> int | None:
    return db.execute(text("SELECT id FROM data_sources WHERE name = :n"), {"n": name}).scalar_one_or_none()


def _noop(_: str) -> None:
    pass


def _multipolygon(geom) -> MultiPolygon | None:
    from shapely.geometry import Polygon

    polys = [p for g in getattr(geom, "geoms", [geom]) for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon)]
    return MultiPolygon(polys) if polys else None


# ----------------------------------------------------------------------------- 1. boundary
def _boundary_from_names(sources: Sources, city, names: list[str], progress: Progress) -> nominatim.Boundary:
    """Union of several named areas, e.g. a city split into two municipal corporations."""
    from shapely.ops import unary_union

    parts = []
    for n in names:
        b = nominatim.fetch_boundary(sources.http, name=n, country=city["country"],
                                     lat=city["latitude"], lon=city["longitude"])
        progress(f"Boundary: '{n}' → {b.display_name} ({b.area_km2:.1f} km², {b.osm_type}/{b.osm_id})")
        parts.append(b)
    geom = _multipolygon(unary_union([p.geometry for p in parts]).buffer(0))
    if geom is None:
        raise IngestError("the named boundaries produced no polygon")
    area = geodesic_area_km2(geom)
    overlap = sum(p.area_km2 for p in parts) - area
    if overlap > 0.05 * area:
        progress(f"Boundary: warning – the named areas overlap by {overlap:.1f} km²")
    return nominatim.Boundary(
        geometry=geom, osm_type="+".join(p.osm_type for p in parts), osm_id=parts[0].osm_id,
        display_name=" + ".join(p.display_name.split(",")[0] for p in parts), area_km2=area, place_rank=None,
        source_url=" ".join(p.source_url for p in parts))


def _boundary_from_file(path: str) -> nominatim.Boundary:
    """A user-supplied boundary (GeoJSON / GeoPackage / Shapefile, any CRS); all polygons are merged."""
    import geopandas as gpd
    from shapely.ops import unary_union

    p = Path(path).expanduser()
    if not p.exists():
        raise IngestError(f"boundary file not found: {p}")
    try:
        gdf = gpd.read_file(p)
    except Exception as exc:
        raise IngestError(f"cannot read {p.name}: {exc}") from exc
    if gdf.crs is None:
        raise IngestError(f"{p.name} has no coordinate reference system")
    gdf = gdf[gdf.geometry.notna() & gdf.geom_type.isin(["Polygon", "MultiPolygon"])].to_crs(4326)
    geom = _multipolygon(unary_union(list(gdf.geometry)).buffer(0)) if not gdf.empty else None
    if geom is None:
        raise IngestError(f"{p.name} contains no polygons")
    return nominatim.Boundary(geometry=geom, osm_type="file", osm_id=0, display_name=p.name,
                              area_km2=geodesic_area_km2(geom), place_rank=None, source_url=p.name)


def ingest_boundary(db: Session, city_id: int, sources: Sources, progress: Progress = _noop, *,
                    names: list[str] | None = None, file: str | None = None) -> dict[str, Any]:
    """Store the city boundary. By default the OSM administrative area matching the
    city name; ``names`` merges several named areas (e.g. Dhaka North + South City
    Corporations), ``file`` uses a local boundary file instead."""
    city = _city(db, city_id)
    if file:
        progress(f"Boundary: reading {Path(file).name}")
        b = _boundary_from_file(file)
    elif names:
        progress(f"Boundary: searching OpenStreetMap (Nominatim) for {len(names)} named area(s)")
        b = _boundary_from_names(sources, city, names, progress)
    else:
        progress(f"Boundary: searching OpenStreetMap (Nominatim) for {city['name']}, {city['country']}")
        try:
            b = nominatim.fetch_boundary(sources.http, name=city["name"], country=city["country"],
                                         lat=city["latitude"], lon=city["longitude"])
        except ConfigurationError:
            raise  # a local setting is wrong – another OSM service would refuse for the same reason
        except SourceError as first:
            progress(f"Boundary: Nominatim failed ({first}); trying Overpass with the city coordinates")
            try:
                b = overpass.fetch_boundary_at(sources.http, name=city["name"], lat=city["latitude"],
                                               lon=city["longitude"])
            except SourceError as second:
                raise SourceError(f"Nominatim: {first} | Overpass: {second}") from second
    wkt = b.geometry.wkt
    db.execute(text("UPDATE cities SET geometry = ST_Multi(ST_GeomFromText(:g, 4326)) WHERE id = :c"),
               {"g": wkt, "c": city_id})
    area_name = "City boundary (local file)" if b.osm_type == "file" else "City boundary (OpenStreetMap)"
    updated = db.execute(text("""
        UPDATE analysis_areas SET boundary_geometry = ST_Multi(ST_GeomFromText(:g, 4326))
        WHERE city_id = :c AND project_id IS NULL AND area_type = 'city_boundary' RETURNING id"""),
        {"g": wkt, "c": city_id}).scalar_one_or_none()
    if updated is None:
        db.execute(text("""
            INSERT INTO analysis_areas (city_id, name, area_type, boundary_geometry)
            VALUES (:c, :n, 'city_boundary', ST_Multi(ST_GeomFromText(:g, 4326)))"""),
            {"c": city_id, "n": area_name, "g": wkt})
    db.commit()
    progress(f"Boundary: {b.display_name} ({b.area_km2:.1f} km²"
             f"{'' if b.osm_type == 'file' or '+' in b.osm_type else f', {b.osm_type}/{b.osm_id}'})")
    if b.area_km2 > 1000:
        progress("Boundary: note – over 1,000 km². If this is a district or region rather than the city, "
                 "re-run with --boundary-name (one per municipal area) or --boundary-file.")
    return {"display_name": b.display_name, "area_km2": round(b.area_km2, 2), "osm": f"{b.osm_type}/{b.osm_id}",
            "source_url": b.source_url}


# ----------------------------------------------------------------------------- 2. green spaces
def ingest_green_spaces(db: Session, city_id: int, sources: Sources, progress: Progress = _noop) -> dict[str, Any]:
    city = _city(db, city_id)
    boundary = _boundary(city)
    progress("Green spaces: querying OpenStreetMap (Overpass) – this can take a minute")
    features = overpass.fetch_green_spaces(sources.http, boundary)
    ds_id = _data_source_id(db, "openstreetmap")
    db.execute(text("DELETE FROM green_spaces WHERE city_id = :c AND source = 'openstreetmap' AND NOT is_sample"),
               {"c": city_id})
    if features:
        db.execute(text("""
            INSERT INTO green_spaces (city_id, data_source_id, name, green_space_type, geometry, source,
                                      source_feature_id, is_public)
            VALUES (:c, :ds, :name, :type, ST_Multi(ST_GeomFromText(:g, 4326)), 'openstreetmap', :fid, :pub)"""),
            [{"c": city_id, "ds": ds_id, "name": f.name, "type": f.green_space_type, "g": f.geometry.wkt,
              "fid": f.osm_id, "pub": f.is_public} for f in features])
    db.commit()
    by_type = Counter(f.green_space_type for f in features)
    total = sum(f.area_m2 for f in features) / 1e6
    progress(f"Green spaces: {len(features)} polygons, {total:.1f} km² (overlaps counted once per feature)")
    return {"count": len(features), "total_area_km2": round(total, 3), "by_type": dict(by_type)}


# ----------------------------------------------------------------------------- 3. satellite
UPSERT_OBSERVATION = text("""
    INSERT INTO satellite_observations
      (city_id, data_source_id, satellite_name, sensor_name, product_type, scene_id, acquisition_date,
       acquisition_end_date, processing_date, cloud_percentage, source_dataset, raster_storage_url,
       band_information, spatial_resolution, footprint, metadata, is_sample)
    VALUES (:city, :ds, :sat, :sensor, :ptype, :scene, :d0, :d1, now(), :cloud, :src, :url,
            CAST(:bands AS jsonb), :res, ST_Multi(ST_GeomFromText(:fp, 4326)), CAST(:meta AS jsonb), false)
    ON CONFLICT (city_id, source_dataset, scene_id, product_type) DO UPDATE SET
       processing_date = now(), cloud_percentage = EXCLUDED.cloud_percentage,
       raster_storage_url = EXCLUDED.raster_storage_url, band_information = EXCLUDED.band_information,
       footprint = EXCLUDED.footprint, metadata = EXCLUDED.metadata
    RETURNING id
""")


def _ingest_scene(db: Session, city, boundary: MultiPolygon, spec: stac.DatasetSpec, scene: stac.Scene,
                  sources: Sources, ds_id: int | None, progress: Progress) -> list[int]:
    missing = stac.missing_assets(spec, scene)
    if missing:
        raise IngestError(f"{scene.id}: assets {missing} not in item (has {sorted(scene.assets)[:12]}…)")
    bands: dict[str, Any] = {}
    valid_fractions = []
    scene_dir = None
    for a in spec.assets:
        href = scene.assets[a.key]["href"]
        dst = storage.raster_path(city["city_code"], spec.name, scene.id, a.key)
        progress(f"  {spec.name} {scene.id}: clipping {a.key}")
        r = clip_to_cog(sources.sign(href), boundary, dst, categorical=a.categorical)
        scene_dir = r.path.parent
        valid_fractions.append(r.valid_fraction)
        bands[a.key] = {"url": storage.to_url(r.path), "role": a.role, "scale": a.scale, "offset": a.offset,
                        "unit": a.unit, "categorical": a.categorical, "dtype": r.dtype, "nodata": r.nodata,
                        "crs": r.crs, "resolution": list(r.resolution), "shape": list(r.shape),
                        "valid_fraction": r.valid_fraction, "source_href": href.split("?")[0]}
    footprint = _multipolygon(scene.footprint.intersection(boundary.envelope.buffer(0.05))) or scene.footprint
    meta = {"stac_item": scene.id, "collection": scene.collection, "platform": scene.platform,
            "coverage_of_city": scene.coverage, "min_valid_fraction": min(valid_fractions),
            "stac_api": get_settings().stac_api_url, "notes": spec.notes,
            "ingested_at": datetime.now(UTC).isoformat()}
    ids = []
    for ptype in spec.product_types:
        ids.append(db.execute(UPSERT_OBSERVATION, {
            "city": city["id"], "ds": ds_id, "sat": scene.platform or spec.satellite, "sensor": spec.sensor,
            "ptype": ptype, "scene": scene.id, "d0": scene.datetime, "d1": scene.end_datetime,
            "cloud": scene.cloud_cover, "src": spec.collection,
            "url": storage.to_url(scene_dir),
            "bands": json.dumps(bands), "res": spec.resolution_m, "fp": footprint.wkt, "meta": json.dumps(meta),
        }).scalar_one())
    db.commit()
    return ids


def ingest_selected_scenes(db: Session, city_id: int, sources: Sources, *, dataset: str, scene_ids: list[str],
                           progress: Progress = _noop) -> dict[str, Any]:
    """Download exactly these scenes (chosen in the scene picker). Scenes already
    stored with their files are kept as they are."""
    city = _city(db, city_id)
    boundary = _boundary(city)
    spec = stac.DATASETS[dataset]
    if spec.static:
        raise IngestError(f"{dataset} is a static product – it has no scenes to choose")
    have = {r.scene_id for r in db.execute(text("""
        SELECT scene_id FROM satellite_observations
        WHERE city_id = :c AND source_dataset = :s AND NOT is_sample AND scene_id = ANY(:ids)"""),
        {"c": city_id, "s": spec.collection, "ids": list(scene_ids)})}
    todo = [i for i in scene_ids if i not in have]
    stored, errors, skipped = [], [], sorted(have)
    if skipped:
        progress(f"{spec.name}: {len(skipped)} scene(s) already downloaded")
    if todo:
        progress(f"{spec.name}: looking up {len(todo)} scene(s) in {spec.collection}")
        found = {i["id"]: i for i in sources.stac.get_items(spec.collection, todo)}
        ds_id = _data_source_id(db, spec.data_source)
        for sid in todo:
            item = found.get(sid)
            if item is None:
                errors.append(f"{sid}: not found in {spec.collection}")
                continue
            scene = stac.to_scene(item, boundary)
            if scene.coverage < 0.95:
                errors.append(f"{sid}: covers only {scene.coverage:.0%} of the city")
                progress(f"  {sid}: skipped – covers only {scene.coverage:.0%} of the city")
                continue
            try:
                stored += _ingest_scene(db, city, boundary, spec, scene, sources, ds_id, progress)
            except (SourceError, IngestError) as exc:
                db.rollback()
                errors.append(str(exc))
                progress(f"  {sid}: skipped – {exc}")
    progress(f"{spec.name}: {len(todo) - len(errors)} downloaded, {len(skipped)} already stored, {len(errors)} failed")
    return {"dataset": dataset, "requested": list(scene_ids), "already_stored": skipped,
            "downloaded": len(todo) - len(errors), "stored_observations": len(stored), "errors": errors,
            "status": "ok" if len(errors) < len(scene_ids) else "failed"}


def ingest_satellite(db: Session, city_id: int, sources: Sources, *, datasets: tuple[str, ...] = ALL_DATASETS,
                     start: date | None = None, end: date | None = None, max_cloud: float = 20.0,
                     max_scenes: int | None = None, progress: Progress = _noop) -> dict[str, Any]:
    city = _city(db, city_id)
    boundary = _boundary(city)
    if start is None or end is None:
        start, end = default_date_range(city["latitude"])
    results: dict[str, Any] = {}
    for name in datasets:
        spec = stac.DATASETS[name]
        n = max_scenes or spec.default_max_scenes
        progress(f"{spec.name}: searching {spec.collection} {'' if spec.static else f'{start}…{end}'}")
        try:
            scenes, report = stac.find_scenes(sources.stac, spec, boundary, start=start, end=end,
                                              max_cloud=max_cloud, max_scenes=n)
            ds_id = _data_source_id(db, spec.data_source)
            stored, errors, selected = [], [], []
            for scene in scenes:  # best first; fall back to the next candidate on failure
                if len(selected) >= n:
                    break
                try:
                    stored += _ingest_scene(db, city, boundary, spec, scene, sources, ds_id, progress)
                    selected.append({"id": scene.id, "date": scene.datetime.isoformat(),
                                     "cloud_cover": scene.cloud_cover, "coverage": scene.coverage})
                except (SourceError, IngestError) as exc:
                    db.rollback()
                    errors.append(str(exc))
                    progress(f"  {spec.name} {scene.id}: skipped – {exc}")
            report.update(selected=selected, stored_observations=len(stored), errors=errors,
                          status="ok" if stored else ("no_suitable_scenes" if not scenes else "failed"))
            if not scenes:
                progress(f"{spec.name}: no scene covers the city below {max_cloud}% cloud in this period")
        except (SourceError, IngestError) as exc:
            db.rollback()
            report = {"dataset": name, "status": "failed", "errors": [str(exc)]}
            progress(f"{spec.name}: failed – {exc}")
        results[name] = report
    return {"date_range": [start.isoformat(), end.isoformat()], "max_cloud": max_cloud, "datasets": results}


# ----------------------------------------------------------------------------- 4. population
def ingest_population(db: Session, city_id: int, sources: Sources, *, year: int | None = None,
                      local_file: str | None = None, progress: Progress = _noop) -> dict[str, Any]:
    city = _city(db, city_id)
    boundary = _boundary(city)
    if local_file:
        raster = worldpop.PopulationRaster(url=local_file, year=year or 0, title="Local WorldPop file",
                                           doi=None, citation=None, license="CC BY 4.0")
        if not year:
            raise IngestError("--population-year is required with a local file")
    else:
        progress(f"Population: looking up WorldPop rasters for {city['iso_code']}")
        raster = worldpop.find_population_raster(sources.http, city["iso_code"], year)
    progress(f"Population: clipping WorldPop {raster.year} (reads only the city window over HTTP)")
    dst = storage.raster_path(city["city_code"], "worldpop", f"{city['iso_code']}-{raster.year}", "population")
    try:
        r = clip_to_cog(raster.url, boundary, dst)
    except SourceError as exc:
        if local_file or not raster.url.startswith("http"):
            raise
        # Some servers (incl. data.worldpop.org) don't support HTTP range requests:
        # download the country file once, cache it, and clip locally.
        progress(f"Population: remote window read failed ({exc}); falling back to a full download")
        local = worldpop.download_raster(sources.http, raster.url, get_settings().data_cache_dir / "downloads", progress)
        r = clip_to_cog(str(local), boundary, dst)
    lat = city["latitude"]
    res_m = r.resolution[0] * 111_320 * math.cos(math.radians(lat)) if "4326" in r.crs else r.resolution[0]
    bands = {"population": {"url": storage.to_url(r.path), "role": "population_count", "unit": "people per cell",
                            "dtype": r.dtype, "nodata": r.nodata, "crs": r.crs, "resolution": list(r.resolution),
                            "shape": list(r.shape), "valid_fraction": r.valid_fraction,
                            "source_href": raster.url}}
    meta = {"title": raster.title, "doi": raster.doi, "citation": raster.citation, "license": raster.license,
            "alias": worldpop.DEFAULT_ALIAS, "ingested_at": datetime.now(UTC).isoformat()}
    obs_id = db.execute(UPSERT_OBSERVATION, {
        "city": city_id, "ds": _data_source_id(db, "worldpop"), "sat": "WorldPop", "sensor": "Modelled census disaggregation",
        "ptype": "POPULATION", "scene": f"{city['iso_code']}-{raster.year}",
        "d0": date(raster.year, 1, 1), "d1": date(raster.year, 12, 31), "cloud": None,
        "src": f"worldpop-{worldpop.DEFAULT_ALIAS}", "url": storage.to_url(r.path.parent),
        "bands": json.dumps(bands), "res": round(res_m, 1), "fp": boundary.envelope.wkt, "meta": json.dumps(meta),
    }).scalar_one()
    db.commit()
    progress(f"Population: stored {r.shape[1]}×{r.shape[0]} cells at ~{res_m:.0f} m ({r.valid_fraction:.0%} valid)")
    return {"year": raster.year, "observation_id": obs_id, "resolution_m": round(res_m, 1),
            "valid_fraction": r.valid_fraction, "source": raster.url}


# ----------------------------------------------------------------------------- 5. social indicator
def ingest_social(db: Session, city_id: int, *, path: str, name: str, attribute: str | None = None,
                  year: int | None = None, source: str, license: str | None = None,
                  higher_is_more_vulnerable: bool = True, progress: Progress = _noop) -> dict[str, Any]:
    """Register a user-supplied social-sensitivity indicator (UHVI component S).

    ``path`` is a local raster or polygon file; see ``app.gis.social``. The
    indicator replaces any earlier real indicator for the city.
    """
    from app.gis import social

    city = _city(db, city_id)
    boundary = _boundary(city)
    if not name.strip() or not source.strip():
        raise IngestError("give the indicator a name and its source (for provenance)")
    progress(f"Social indicator: importing '{name}' from {Path(path).name}")
    dst = storage.raster_path(city["city_code"], "social", storage.safe(name), "indicator")
    try:
        imp = social.import_indicator(path, boundary, dst, attribute=attribute)
    except social.SocialInputError as exc:
        raise IngestError(str(exc)) from exc
    r = imp.clip
    bands = {"social": {"url": storage.to_url(r.path), "role": "social_indicator", "indicator": name,
                        "attribute": attribute, "higher_is_more_vulnerable": higher_is_more_vulnerable,
                        "dtype": r.dtype, "nodata": None if r.nodata is None or (isinstance(r.nodata, float) and math.isnan(r.nodata)) else r.nodata,
                        "crs": r.crs, "resolution": list(r.resolution), "shape": list(r.shape),
                        "valid_fraction": r.valid_fraction, "value_range": list(imp.value_range),
                        "input_kind": imp.kind, "input_file": Path(path).name}}
    meta = {"indicator": name, "source": source, "license": license, "year": year, "input_kind": imp.kind,
            "features": imp.features, "ingested_at": datetime.now(UTC).isoformat(),
            "note": "User-supplied indicator; must be a rate or share, not a count."}
    db.execute(text("DELETE FROM satellite_observations WHERE city_id = :c AND product_type = 'SOCIAL' AND NOT is_sample"),
               {"c": city_id})
    res = abs(r.resolution[0]) * (111_320 * math.cos(math.radians(city["latitude"])) if "4326" in r.crs else 1)
    obs_id = db.execute(UPSERT_OBSERVATION, {
        "city": city_id, "ds": None, "sat": "User-supplied", "sensor": name[:60], "ptype": "SOCIAL",
        "scene": storage.safe(name), "d0": date(year or datetime.now(UTC).year, 1, 1), "d1": None, "cloud": None,
        "src": source[:120], "url": storage.to_url(r.path.parent), "bands": json.dumps(bands),
        "res": round(res, 1), "fp": boundary.envelope.wkt, "meta": json.dumps(meta),
    }).scalar_one()
    db.commit()
    lo, hi = imp.value_range
    progress(f"Social indicator: stored ({imp.kind}{f', {imp.features} polygons' if imp.features else ''}), "
             f"values {lo:.3g}–{hi:.3g}, {r.valid_fraction:.0%} of the city covered")
    return {"observation_id": obs_id, "indicator": name, "input_kind": imp.kind, "features": imp.features,
            "value_range": [lo, hi], "valid_fraction": r.valid_fraction}


# ----------------------------------------------------------------------------- all
def ingest_all(db: Session, city_id: int, sources: Sources, *, datasets: tuple[str, ...] = ALL_DATASETS,
               start: date | None = None, end: date | None = None, max_cloud: float = 20.0,
               max_scenes: int | None = None, population_year: int | None = None,
               progress: Progress = _noop) -> dict[str, Any]:
    """Run every step; later steps still run if an optional one fails."""
    steps: dict[str, Any] = {}

    def run(name: str, fn: Callable[[], dict[str, Any]], required: bool = False) -> None:
        try:
            steps[name] = {"status": "ok", **fn()}
        except (SourceError, IngestError) as exc:
            db.rollback()
            steps[name] = {"status": "failed", "error": str(exc)}
            progress(f"{name}: failed – {exc}")
            if required:
                raise IngestError(f"{name} failed: {exc}") from exc

    city = _city(db, city_id)
    if city["geom"] is None:
        run("boundary", lambda: ingest_boundary(db, city_id, sources, progress), required=True)
    else:
        steps["boundary"] = {"status": "ok", "note": "already present"}
    run("green_spaces", lambda: ingest_green_spaces(db, city_id, sources, progress))
    run("satellite", lambda: ingest_satellite(db, city_id, sources, datasets=datasets, start=start, end=end,
                                              max_cloud=max_cloud, max_scenes=max_scenes, progress=progress))
    run("population", lambda: ingest_population(db, city_id, sources, year=population_year, progress=progress))
    failed = [k for k, v in steps.items() if v.get("status") == "failed"]
    return {"steps": steps, "failed_steps": failed}


def boundary_geojson(geom: MultiPolygon) -> dict:
    return mapping(geom)
