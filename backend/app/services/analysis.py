"""Stage 6 – GIS analysis pipeline for one city (database ↔ ``app.gis.pipeline``).

``run_analysis`` reads the city's *real* observations (``is_sample = false``)
ingested in Stage 5 and stores:

* ``temperature_statistics`` – one row per Landsat / MODIS (day, night) scene;
* ``vegetation_statistics`` – one row per Sentinel-2 scene;
* ``population_grids``       – WorldPop summed onto the analysis grid;
* ``vulnerability_results``  – one UHVI row per grid cell (component scores, class,
  weights, model version), linked to the job;
* exports – Cloud-Optimised GeoTIFFs of every layer and a GeoJSON of the cells under
  ``<raster storage>/<CITY>/analysis/<run>/``.

Re-running replaces the per-scene statistics and the real population grid, and
adds a new UHVI run (older runs stay queryable by job id).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
import rasterio.shutil
from rasterio.io import MemoryFile
from shapely import wkb
from shapely.geometry import MultiPolygon, mapping
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.gis import pipeline as pl
from app.gis import storage, uhvi
from app.gis.grid import AnalysisGrid

Progress = Callable[[str], None]
MODEL_VERSION = "uhvi-0.3"
POPULATION_SOURCE = "WorldPop"
EXPORT_LAYERS = {  # file name → (description, unit)
    "lst_day_c": ("Land surface temperature, median of Landsat scenes", "°C"),
    "ndvi": ("NDVI, median of Sentinel-2 scenes (land only)", "NDVI"),
    "population": ("Population per cell (WorldPop)", "people"),
    "builtup_pct": ("Built-up share of the cell (ESA WorldCover class 50)", "%"),
    "score_h": ("Heat exposure score H", "0–100"),
    "score_p": ("Population score P", "0–100"),
    "score_g": ("Lack-of-vegetation score G", "0–100"),
    "score_b": ("Built-up score B", "0–100"),
    "score_s": ("Social sensitivity score S", "0–100"),
    "uhvi": ("Urban Heat Vulnerability Index", "0–100"),
}


class AnalysisError(Exception):
    """Expected failure; the message is shown to the user."""


def _noop(_: str) -> None:
    pass


def _f(v: Any, nd: int = 4) -> float | None:
    if v is None:
        return None
    v = float(v)
    return None if not np.isfinite(v) else round(v, nd)


def _load(db: Session, city_id: int):
    city = db.execute(text("""
        SELECT c.id, c.name, c.city_code, c.latitude, ST_AsBinary(c.geometry) AS geom
        FROM cities c WHERE c.id = :c"""), {"c": city_id}).mappings().one_or_none()
    if city is None:
        raise AnalysisError(f"City {city_id} not found")
    if city["geom"] is None:
        raise AnalysisError(f"{city['name']} has no boundary yet – run data ingestion first")
    g = wkb.loads(bytes(city["geom"]))
    boundary = g if isinstance(g, MultiPolygon) else MultiPolygon([g])
    obs = db.execute(text("""
        SELECT id, product_type, scene_id, acquisition_date, satellite_name, source_dataset,
               band_information, metadata
        FROM satellite_observations
        WHERE city_id = :c AND NOT is_sample
        ORDER BY acquisition_date, id"""), {"c": city_id}).mappings().all()
    by_type: dict[str, list] = {}
    for o in obs:
        by_type.setdefault(o["product_type"], []).append(o)
    return city, boundary, by_type


def _missing_files(bands: dict[str, Any]) -> list[str]:
    out = []
    for key, b in bands.items():
        try:
            if not storage.from_url(b["url"]).exists():
                out.append(key)
        except (KeyError, NotImplementedError):
            out.append(key)
    return out


def run_analysis(db: Session, city_id: int, *, resolution_m: float = 250.0,
                 weights: dict[str, float] | None = None, model_version: str = MODEL_VERSION,
                 hotspot_k: float = 1.0, ndvi_threshold: float = 0.3, classification_method: str = "equal_interval",
                 scene_ids: list[str] | None = None, job_id: int | None = None,
                 progress: Progress = _noop) -> dict[str, Any]:
    """``scene_ids`` (from the scene picker) restricts each time-varying product to the
    listed scenes; a product none of whose scenes is listed keeps all its scenes, so
    choosing Landsat dates does not drop Sentinel-2."""
    weights = uhvi.validate_weights(weights or uhvi.DEFAULT_WEIGHTS)
    if classification_method not in uhvi.CLASSIFICATION_METHODS:
        raise AnalysisError(f"Unknown classification method '{classification_method}'")
    city, boundary, obs = _load(db, city_id)
    if not obs:
        raise AnalysisError(f"No real observations stored for {city['name']} – run data ingestion first")
    if scene_ids:
        chosen = set(scene_ids)
        for ptype in ("LST", "LST_DAY", "LST_NIGHT", "SURFACE_REFLECTANCE"):
            rows = obs.get(ptype, [])
            picked = [o for o in rows if o["scene_id"] in chosen]
            if picked:
                obs[ptype] = picked
        unknown = chosen - {o["scene_id"] for rows in obs.values() for o in rows}
        if unknown:
            raise AnalysisError(f"Scene(s) not downloaded for this city: {', '.join(sorted(unknown))}")
    if weights["S"] > 0 and not obs.get("SOCIAL"):
        raise AnalysisError("Weight S > 0 needs a social indicator for this city – import one first "
                            "(python -m scripts.ingest --steps social …), or set S to 0")

    grid = AnalysisGrid.from_boundary(boundary, resolution_m)
    if not grid.inside.any():
        raise AnalysisError("The city boundary is smaller than one analysis cell; use a finer resolution")
    progress(f"Analysis grid: {grid.width}×{grid.height} cells of {resolution_m:.0f} m in {grid.crs.to_string()}, "
             f"{int(grid.inside.sum())} inside the city")
    summary: dict[str, Any] = {"grid": {"crs": grid.crs.to_string(), "resolution_m": resolution_m,
                                        "cells_inside": int(grid.inside.sum())}, "scenes": {}, "skipped": []}

    def usable(o) -> bool:
        missing = _missing_files(o["band_information"] or {})
        if missing:
            summary["skipped"].append({"scene": o["scene_id"], "reason": f"raster files missing: {missing}"})
            progress(f"  skipped {o['scene_id']}: raster files missing ({', '.join(missing)})")
        return not missing

    # --- heat -------------------------------------------------------------------------
    landsat, modis_day, modis_night = [], [], []
    temp_rows = []
    for o in [o for o in obs.get("LST", []) if usable(o)]:
        progress(f"Landsat LST {o['acquisition_date']}: masking clouds (QA_PIXEL), converting to °C")
        r = pl.landsat_lst(o["band_information"], boundary, grid, hotspot_k=hotspot_k)
        landsat.append(r)
        temp_rows.append((o, r))
    for ptype, night, bucket in (("LST_DAY", False, modis_day), ("LST_NIGHT", True, modis_night)):
        for o in [o for o in obs.get(ptype, []) if usable(o)]:
            progress(f"MODIS {'night' if night else 'day'} LST {o['acquisition_date']}: QC filtering")
            r = pl.modis_lst(o["band_information"], boundary, grid, night=night, hotspot_k=hotspot_k)
            bucket.append(r)
            temp_rows.append((o, r))

    # --- vegetation ---------------------------------------------------------------------
    s2, veg_rows = [], []
    for o in [o for o in obs.get("SURFACE_REFLECTANCE", []) if usable(o)]:
        progress(f"Sentinel-2 NDVI {o['acquisition_date']}: masking clouds/water (SCL)")
        meta = o["metadata"] or {}
        r = pl.sentinel2_ndvi(o["band_information"], boundary, grid, acquired=o["acquisition_date"],
                              processing_baseline=meta.get("processing_baseline"), threshold=ndvi_threshold)
        s2.append(r)
        veg_rows.append((o, r))

    # --- population & land cover ----------------------------------------------------------
    population = None
    pop_obs = [o for o in obs.get("POPULATION", []) if usable(o)]
    pop_year = None
    if pop_obs:
        o = max(pop_obs, key=lambda x: x["acquisition_date"])
        pop_year = o["acquisition_date"].year
        progress(f"Population: summing WorldPop {pop_year} onto the grid")
        population, pinfo = pl.population_grid(o["band_information"]["population"], grid)
        summary["population"] = {"year": pop_year, **{k: _f(v, 4) for k, v in pinfo.items()}}
    builtup = None
    lc_obs = [o for o in obs.get("LAND_COVER", []) if usable(o)]
    if lc_obs:
        newest = max(o["acquisition_date"].year for o in lc_obs)
        tiles = [o["band_information"] for o in lc_obs if o["acquisition_date"].year == newest]
        progress(f"Built-up share: mosaicking {len(tiles)} WorldCover {newest} tile(s)")
        builtup = pl.builtup_fraction(tiles, grid)
        summary["land_cover_year"] = newest

    social, social_info = None, None
    soc_obs = [o for o in obs.get("SOCIAL", []) if usable(o)]
    if soc_obs:
        o = soc_obs[-1]
        band = o["band_information"]["social"]
        progress(f"Social indicator: '{band.get('indicator')}' onto the grid")
        social = pl.social_grid(band, grid)
        social_info = {"indicator": band.get("indicator"), "source": o["source_dataset"],
                       "higher_is_more_vulnerable": band.get("higher_is_more_vulnerable", True)}
        summary["social"] = social_info

    # --- composites & index ------------------------------------------------------------------
    heat = pl.composite(landsat)
    heat_source = "Landsat 8/9 ST_B10 (30 m, median of scenes)"
    if heat is None and modis_day:
        heat = pl.composite(modis_day)
        heat_source = "MODIS daytime LST (~1 km) – coarse; Landsat unavailable"
    ndvi = pl.composite(s2)
    comp = pl.components(lst=heat, ndvi=ndvi, population=population, builtup=builtup, grid=grid, weights=weights,
                         social=social, method=classification_method,
                         social_higher_is_worse=bool(social_info["higher_is_more_vulnerable"]) if social_info else True)
    inputs = {"H": heat is not None, "P": population is not None, "G": ndvi is not None, "B": builtup is not None,
              "S": social is not None}
    missing = [k for k, ok in inputs.items() if not ok and weights[k] > 0]
    if missing:
        progress(f"Warning: no input for component(s) {missing} – UHVI is null for every cell")

    # --- store ----------------------------------------------------------------------------
    run_ts = datetime.now(UTC)
    _store_temperature(db, city_id, temp_rows)
    _store_vegetation(db, city_id, veg_rows, ndvi_threshold)
    cells = grid.cell_polygons_wgs84()
    if population is not None:
        _store_population(db, city_id, population, cells, pop_year, resolution_m)
    raw = {"lst": heat, "ndvi": ndvi, "pop": population,
           "bu": None if builtup is None else builtup * 100, "soc": social}
    n_rows, classes = _store_vulnerability(db, city_id, comp, cells, weights, model_version, job_id, run_ts, raw)
    db.commit()
    progress(f"Stored {len(temp_rows)} temperature and {len(veg_rows)} vegetation statistics, "
             f"{n_rows} UHVI cells")

    run_id = f"job-{job_id}" if job_id else run_ts.strftime("run-%Y%m%dT%H%M%S")
    layers = {"lst_day_c": heat, "ndvi": ndvi, "population": population,
              "builtup_pct": None if builtup is None else builtup * 100,
              "score_h": comp.H, "score_p": comp.P, "score_g": comp.G, "score_b": comp.B,
              "score_s": comp.S if social is not None else None, "uhvi": comp.uhvi}
    exports = export_layers(city["city_code"], run_id, grid, layers, comp, cells, model_version, weights)
    progress(f"Exports written: {len(exports)} files")

    scored = comp.uhvi[np.isfinite(comp.uhvi)]
    summary.update({
        "scenes": {"landsat": len(landsat), "modis_day": len(modis_day), "modis_night": len(modis_night),
                   "sentinel2": len(s2), "population": len(pop_obs), "worldcover_tiles": len(lc_obs)},
        "heat_source": heat_source if heat is not None else None,
        "scenes_used": {pt: [{"id": o["scene_id"], "date": o["acquisition_date"].isoformat()} for o in obs.get(pt, [])]
                        for pt in ("LST", "LST_DAY", "LST_NIGHT", "SURFACE_REFLECTANCE") if obs.get(pt)},
        "scene_selection": "chosen" if scene_ids else "all stored",
        "components_available": inputs,
        "uhvi": {"model_version": model_version, "weights": weights, "units": n_rows,
                 "classification_method": comp.method, "class_breaks": [round(b, 3) for b in comp.breaks],
                 "dominant_components": dict(Counter(d for d in comp.dominant.ravel() if d)),
                 "scored_units": int(scored.size), "mean": _f(scored.mean(), 2) if scored.size else None,
                 "class_counts": dict(classes), "analysis_date": run_ts.isoformat()},
        "exports": exports,
        "is_sample": False,
    })
    # Provenance next to the files: which scenes, weights and breaks produced them.
    meta_path = storage.raster_path(city["city_code"], "analysis", run_id, "run").with_suffix(".json")
    meta_path.write_text(json.dumps({k: v for k, v in summary.items() if k != "exports"}, indent=2, default=str))
    summary["exports"]["run.json"] = storage.to_url(meta_path)
    return summary


def run_directory(city_code: str, analysis_job_id: int | None, analysis_date: datetime) -> Path:
    """Where ``run_analysis`` wrote the exports of a run (may not exist, e.g. for a
    recomputed or sample run)."""
    run_id = (f"job-{analysis_job_id}" if analysis_job_id
              else analysis_date.astimezone(UTC).strftime("run-%Y%m%dT%H%M%S"))
    return storage.dataset_dir(city_code, "analysis", run_id)


# ----------------------------------------------------------------------------- storage
def _store_temperature(db: Session, city_id: int, rows) -> None:
    if not rows:
        return
    ids = [o["id"] for o, _ in rows]
    db.execute(text("DELETE FROM temperature_statistics WHERE observation_id = ANY(:ids) AND NOT is_sample"),
               {"ids": ids})
    db.execute(text("""
        INSERT INTO temperature_statistics
          (city_id, observation_id, time_of_day, mean_lst, min_lst, max_lst, median_lst, baseline_lst,
           hotspot_area_km2, valid_pixel_fraction, observation_date, is_sample)
        VALUES (:c, :o, :tod, :mean, :min, :max, :med, :base, :hot, :vpf, :d, false)"""),
        [{"c": city_id, "o": o["id"], "tod": r.stats["time_of_day"], "mean": _f(r.stats["mean"]),
          "min": _f(r.stats["min"]), "max": _f(r.stats["max"]), "med": _f(r.stats["median"]),
          "base": _f(r.stats["baseline"]), "hot": _f(r.stats["hotspot_area_km2"]),
          "vpf": _f(r.stats["valid_pixel_fraction"]), "d": o["acquisition_date"]} for o, r in rows])


def _store_vegetation(db: Session, city_id: int, rows, threshold: float) -> None:
    if not rows:
        return
    ids = [o["id"] for o, _ in rows]
    db.execute(text("DELETE FROM vegetation_statistics WHERE observation_id = ANY(:ids) AND NOT is_sample"),
               {"ids": ids})
    db.execute(text("""
        INSERT INTO vegetation_statistics
          (city_id, observation_id, observation_date, mean_ndvi, vegetation_percentage,
           low_vegetation_area_km2, ndvi_vegetation_threshold, valid_pixel_fraction, is_sample)
        VALUES (:c, :o, :d, :ndvi, :pct, :low, :thr, :vpf, false)"""),
        [{"c": city_id, "o": o["id"], "d": o["acquisition_date"], "ndvi": _f(r.stats["mean"]),
          "pct": _f(r.stats["vegetation_percentage"]), "low": _f(r.stats["low_vegetation_area_km2"]),
          "thr": threshold, "vpf": _f(r.stats["valid_pixel_fraction"])} for o, r in rows])


def _store_population(db: Session, city_id: int, pop: np.ndarray, cells, year: int, res: float) -> None:
    db.execute(text("DELETE FROM population_grids WHERE city_id = :c AND source = :s AND year = :y AND NOT is_sample"),
               {"c": city_id, "s": POPULATION_SOURCE, "y": year})
    ds = db.execute(text("SELECT id FROM data_sources WHERE name = 'worldpop'")).scalar_one_or_none()
    db.execute(text("""
        INSERT INTO population_grids (city_id, data_source_id, source, year, cell_resolution_m,
                                      population_count, grid_geometry, is_sample)
        VALUES (:c, :ds, :s, :y, :res, :p, ST_GeomFromText(:g, 4326), false)"""),
        [{"c": city_id, "ds": ds, "s": POPULATION_SOURCE, "y": year, "res": res,
          "p": _f(max(float(pop[r, c]), 0.0), 2) if np.isfinite(pop[r, c]) else None, "g": poly.geoms[0].wkt}
         for (r, c), poly in cells.items()])


def _store_vulnerability(db: Session, city_id: int, comp: pl.Components, cells, weights, model_version,
                         job_id, run_ts, raw: dict[str, np.ndarray | None] | None = None) -> tuple[int, Counter]:
    classes: Counter = Counter()
    rows = []
    raw = raw or {}

    def rv(key: str, r: int, c: int, nd: int) -> float | None:
        a = raw.get(key)
        return None if a is None else _f(a[r, c], nd)

    for (r, c), poly in cells.items():
        cls = comp.classes[r, c]
        classes[cls or "No data"] += 1
        rows.append({"c": city_id, "j": job_id, "h": _f(comp.H[r, c], 2), "p": _f(comp.P[r, c], 2),
                     "g": _f(comp.G[r, c], 2), "b": _f(comp.B[r, c], 2), "s": _f(comp.S[r, c], 2),
                     "u": _f(comp.uhvi[r, c], 2), "cl": cls, "mv": model_version, "w": json.dumps(weights),
                     "m": comp.method, "br": json.dumps([round(b, 4) for b in comp.breaks]),
                     "lst": rv("lst", r, c, 2), "ndvi": rv("ndvi", r, c, 4),
                     "pop": None if rv("pop", r, c, 2) is None else max(rv("pop", r, c, 2), 0.0),
                     "bu": rv("bu", r, c, 2), "soc": rv("soc", r, c, 5),
                     "d": run_ts, "geom": poly.wkt})
    db.execute(text("""
        INSERT INTO vulnerability_results
          (city_id, analysis_job_id, heat_score, population_score, vegetation_score, builtup_score, social_score,
           final_uhvi, classification, model_version, weights, classification_method, class_breaks,
           lst_day_c, ndvi, population_count, builtup_pct, social_value, analysis_date, geometry, is_sample)
        VALUES (:c, :j, :h, :p, :g, :b, :s, :u, :cl, :mv, CAST(:w AS jsonb), :m, CAST(:br AS jsonb),
                :lst, :ndvi, :pop, :bu, :soc, :d, ST_GeomFromText(:geom, 4326), false)"""),
        rows)
    return len(rows), classes


# ----------------------------------------------------------------------------- exports
def _write_cog(path: Path, array: np.ndarray, grid: AnalysisGrid, description: str, unit: str) -> None:
    data = np.where(grid.inside & np.isfinite(array), array, np.nan).astype("float32")
    profile = {"driver": "GTiff", "dtype": "float32", "count": 1, "width": grid.width, "height": grid.height,
               "crs": grid.crs, "transform": grid.transform, "nodata": np.nan}
    with MemoryFile() as mem:
        with mem.open(**profile) as dst:
            dst.write(data, 1)
            dst.set_band_description(1, description)
            dst.update_tags(1, unit=unit)
            dst.update_tags(SOURCE="GeoHeat Intelligence", NOTE="NaN = no data")
        rasterio.shutil.copy(mem.name, str(path), driver="COG", compress="DEFLATE", predictor="3")


def export_layers(city_code: str, run_id: str, grid: AnalysisGrid, layers: dict[str, np.ndarray | None],
                  comp: pl.Components, cells, model_version: str, weights: dict[str, float]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, arr in layers.items():
        if arr is None:
            continue
        path = storage.raster_path(city_code, "analysis", run_id, name)
        desc, unit = EXPORT_LAYERS[name]
        _write_cog(path, arr, grid, desc, unit)
        out[f"{name}.tif"] = storage.to_url(path)

    features = []
    for (r, c), poly in cells.items():
        features.append({"type": "Feature", "geometry": mapping(poly), "properties": {
            "row": r, "col": c, "lst_day_c": _f(layers["lst_day_c"][r, c], 2) if layers["lst_day_c"] is not None else None,
            "ndvi": _f(layers["ndvi"][r, c], 3) if layers["ndvi"] is not None else None,
            "population": _f(layers["population"][r, c], 1) if layers["population"] is not None else None,
            "builtup_pct": _f(layers["builtup_pct"][r, c], 1) if layers["builtup_pct"] is not None else None,
            "H": _f(comp.H[r, c], 2), "P": _f(comp.P[r, c], 2), "G": _f(comp.G[r, c], 2), "B": _f(comp.B[r, c], 2),
            "S": _f(comp.S[r, c], 2), "uhvi": _f(comp.uhvi[r, c], 2), "class": comp.classes[r, c],
            "dominant": comp.dominant[r, c] if comp.dominant is not None else None}})
    gj_path = storage.raster_path(city_code, "analysis", run_id, "cells").with_suffix(".geojson")
    gj_path.write_text(json.dumps({"type": "FeatureCollection", "features": features, "metadata": {
        "model_version": model_version, "weights": weights, "crs": "EPSG:4326",
        "classification_method": comp.method, "class_breaks": list(comp.breaks),
        "grid_crs": grid.crs.to_string(), "resolution_m": grid.resolution,
        "caveat": "UHVI is an initial, unvalidated index of within-city relative heat vulnerability. "
                  "LST is land surface temperature, not air temperature."}}, separators=(",", ":")))
    out["cells.geojson"] = storage.to_url(gj_path)
    return out


# ----------------------------------------------------------------------------- sensitivity (Stage 7)
_RUN_SQL = text("""
    WITH run AS (
        SELECT analysis_date AS d FROM vulnerability_results
        WHERE city_id = :c AND (CAST(:j AS integer) IS NULL OR analysis_job_id = :j)
        ORDER BY is_sample, analysis_date DESC LIMIT 1)
    SELECT v.id, v.heat_score, v.population_score, v.vegetation_score, v.builtup_score, v.social_score,
           v.weights, v.classification_method, v.model_version, v.is_sample, v.analysis_date, v.analysis_job_id
    FROM vulnerability_results v, run
    WHERE v.city_id = :c AND v.analysis_date = run.d ORDER BY v.id
""")


def run_sensitivity(db: Session, city_id: int, *, run_job_id: int | None = None, draws: int = 500,
                    concentration: float = 50.0, delta: float = 0.1, seed: int = 0,
                    progress: Progress = _noop) -> dict[str, Any]:
    """Weight sensitivity of a stored UHVI run (default: the city's latest, real first).
    Writes ``class_stability`` onto that run's rows and returns the summary."""
    from app.gis import sensitivity

    rows = db.execute(_RUN_SQL, {"c": city_id, "j": run_job_id}).mappings().all()
    if not rows:
        raise AnalysisError("No UHVI run found for this city – run a 'full' analysis first")
    first = rows[0]
    cols = {"H": "heat_score", "P": "population_score", "G": "vegetation_score", "B": "builtup_score", "S": "social_score"}
    scores = {k: np.array([np.nan if r[c] is None else r[c] for r in rows], dtype=np.float64) for k, c in cols.items()}
    progress(f"Sensitivity: {len(rows)} units of the {first['analysis_date']:%Y-%m-%d %H:%M} run "
             f"({first['model_version']}, {first['classification_method']}), {draws} weight draws")
    try:
        res = sensitivity.analyse(scores, first["weights"], method=first["classification_method"], draws=draws,
                                  concentration=concentration, delta=delta, seed=seed)
    except ValueError as exc:
        raise AnalysisError(str(exc)) from exc
    db.execute(text("UPDATE vulnerability_results SET class_stability = :s WHERE id = :id"),
               [{"id": r["id"], "s": _f(st, 4)} for r, st in zip(rows, res["stability"], strict=True)])
    db.commit()
    s = res["summary"]
    progress(f"Sensitivity: mean class stability {s['mean_class_stability']:.0%}, "
             f"{s['robust_unit_share']:.0%} of units robust (≥80 %), most influential weight: {s['most_influential']}")
    return {**s, "run": {"analysis_date": first["analysis_date"].isoformat(), "analysis_job_id": first["analysis_job_id"],
                         "model_version": first["model_version"], "is_sample": bool(first["is_sample"])}}
