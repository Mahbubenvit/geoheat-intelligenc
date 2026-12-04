"""Exports (Stage 9): a city's latest results as GIS files and tables.

* ``cells``   – every UHVI grid cell of the latest run (real first) with its scores,
                class, main driver, robustness and physical inputs;
* ``zones``   – the Climate Action Planner's priority zones;
* ``bundle``  – a ZIP for desktop GIS: one GeoPackage (cells, zones, boundary, green
                spaces), CSV tables (cells, zones, per-scene statistics), the run's
                GeoTIFFs and ``run.json`` when they exist, ``metadata.json`` and a README
                with caveats, data sources and licences.

Values are written as stored; missing values stay empty (NULL), never 0.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
from shapely import wkb
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.gis import uhvi
from app.services import planner
from app.services.analysis import run_directory
from app.services.places import ensure_city

CELL_COLUMNS = ["id", "final_uhvi", "classification", "dominant_component", "class_stability", "heat_score",
                "population_score", "vegetation_score", "builtup_score", "social_score", "lst_day_c", "ndvi",
                "population_count", "builtup_pct", "social_value", "model_version", "classification_method",
                "analysis_date", "is_sample"]

_CELLS_SQL = text("""
    WITH run AS (SELECT analysis_date AS d FROM vulnerability_results WHERE city_id = :c
                 ORDER BY is_sample, analysis_date DESC LIMIT 1)
    SELECT v.id, v.final_uhvi, v.classification, v.class_stability, v.heat_score, v.population_score,
           v.vegetation_score, v.builtup_score, v.social_score, v.lst_day_c, v.ndvi, v.population_count,
           v.builtup_pct, v.social_value, v.model_version, v.classification_method, v.class_breaks, v.weights,
           v.analysis_date, v.analysis_job_id, v.is_sample, ST_AsBinary(v.geometry) AS geom
    FROM vulnerability_results v, run WHERE v.city_id = :c AND v.analysis_date = run.d ORDER BY v.id
""")

README = """GeoHeat Intelligence – data export
==================================

City: {city} ({code}), exported {now} UTC.
UHVI run: {model} · weights {weights} · classes: {method} · computed {run_date}{sample}

Files
-----
geoheat.gpkg            GeoPackage (EPSG:4326) with layers
                          uhvi_cells      one {res} cell per row: UHVI, class, scores, inputs
                          priority_zones  Climate Action Planner zones (top 10 % cells)
                          city_boundary   analysed boundary
                          green_spaces    OpenStreetMap green spaces
cells.csv / zones.csv   the same attributes without geometry (cells: centre lat/lon)
temperature_per_scene.csv, vegetation_per_scene.csv   city statistics per satellite scene
rasters/*.tif           Cloud-Optimised GeoTIFFs of the run (UTM, float32, NaN = no data){no_rasters}
run.json                the run's provenance (scenes used, weights, breaks){no_runjson}
metadata.json           machine-readable summary of this export

Columns
-------
heat_score H, population_score P, vegetation_score G (lack of vegetation), builtup_score B,
social_score S: 0–100. final_uhvi = Σ weight × score. lst_day_c: land surface temperature (°C),
ndvi: vegetation index, population_count: people in the cell (WorldPop), builtup_pct: built-up
share (ESA WorldCover). class_stability: share of random weightings that keep the cell's class.
Empty values mean no data – never zero.

Caveats
-------
* LST is satellite land surface temperature around 10:30 local time, not air temperature.
* Sentinel-2 has no thermal band; it is used for NDVI only.
* The UHVI is an initial, unvalidated index of relative vulnerability within this city; it is not
  comparable between cities and its weights are a judgement.
* Planner measures are typical options to examine locally; no effect, cost or feasibility is estimated.

Data sources and licences
-------------------------
{sources}
"""


def _cells(db: Session, city_id: int) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(_CELLS_SQL, {"c": city_id}).mappings().all()]


def cells_frame(db: Session, city_id: int) -> gpd.GeoDataFrame:
    rows = _cells(db, city_id)
    if not rows:
        return gpd.GeoDataFrame({c: [] for c in CELL_COLUMNS}, geometry=[], crs=4326)
    weights = uhvi.validate_weights(rows[0]["weights"])
    for r in rows:
        r["dominant_component"] = uhvi.dominant_component(
            {"H": r["heat_score"], "P": r["population_score"], "G": r["vegetation_score"], "B": r["builtup_score"],
             "S": r["social_score"]}, weights) if r["final_uhvi"] is not None else None
        r["analysis_date"] = r["analysis_date"].astimezone(UTC).isoformat()
    geoms = [wkb.loads(bytes(r["geom"])) for r in rows]
    return gpd.GeoDataFrame([{c: r[c] for c in CELL_COLUMNS} for r in rows], geometry=geoms, crs=4326)


def zones_frame(db: Session, city_id: int) -> gpd.GeoDataFrame:
    fc = planner.priority_zones(db, city_id, limit=100)
    rows = planner.zones_summary_table(fc)
    if not rows:
        return gpd.GeoDataFrame({"rank": []}, geometry=[], crs=4326)
    return gpd.GeoDataFrame.from_features(
        [{"type": "Feature", "geometry": f["geometry"], "properties": row} for f, row in zip(fc["features"], rows, strict=True)],
        crs=4326)


def _csv(rows: list[dict[str, Any]], columns: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in columns})
    return buf.getvalue()


def cells_csv(gdf: gpd.GeoDataFrame) -> str:
    df = gdf.copy()
    if len(df):
        pts = df.geometry.representative_point()
        df["lat"], df["lon"] = pts.y.round(6), pts.x.round(6)
    else:
        df["lat"], df["lon"] = [], []
    df = df.drop(columns="geometry")
    return _csv(df.astype(object).where(df.notna(), None).to_dict("records"), [*CELL_COLUMNS, "lat", "lon"])


def _stats_rows(db: Session, city_id: int, table: str) -> tuple[list[dict[str, Any]], list[str]]:
    cols = {"temperature_statistics": ["observation_date", "time_of_day", "mean_lst", "min_lst", "max_lst",
                                       "median_lst", "baseline_lst", "hotspot_area_km2", "valid_pixel_fraction"],
            "vegetation_statistics": ["observation_date", "mean_ndvi", "vegetation_percentage",
                                      "low_vegetation_area_km2", "ndvi_vegetation_threshold", "valid_pixel_fraction"]}[table]
    q = text(f"""
        WITH pref AS (SELECT bool_or(NOT is_sample) AS has_real FROM {table} WHERE city_id = :c)
        SELECT {", ".join("t." + c for c in cols)}, o.satellite_name, o.scene_id, o.source_dataset, t.is_sample
        FROM {table} t JOIN satellite_observations o ON o.id = t.observation_id, pref
        WHERE t.city_id = :c AND t.is_sample = NOT coalesce(pref.has_real, false)
        ORDER BY t.observation_date""")
    return [dict(r) for r in db.execute(q, {"c": city_id}).mappings()], [*cols, "satellite_name", "scene_id",
                                                                          "source_dataset", "is_sample"]


def build_bundle(db: Session, city_id: int, dest: Path) -> dict[str, Any]:
    """Write the export ZIP to ``dest``; return its metadata."""
    city = ensure_city(db, city_id)
    cells = cells_frame(db, city_id)
    if cells.empty:
        raise LookupError("No UHVI results for this city yet – run the analysis first")
    zones = zones_frame(db, city_id)
    first = _cells(db, city_id)[0]
    boundary = db.execute(text("SELECT ST_AsBinary(geometry) FROM cities WHERE id = :c"), {"c": city_id}).scalar()
    greens = db.execute(text("""SELECT name, green_space_type, area_m2, source, ST_AsBinary(geometry) AS g
                                FROM green_spaces WHERE city_id = :c"""), {"c": city_id}).mappings().all()
    sources = db.execute(text("""SELECT provider, dataset_name, license, documentation_url FROM data_sources
                                 ORDER BY provider, dataset_name""")).mappings().all()
    temps, tcols = _stats_rows(db, city_id, "temperature_statistics")
    vegs, vcols = _stats_rows(db, city_id, "vegetation_statistics")
    run_dir = run_directory(city.city_code, first["analysis_job_id"], first["analysis_date"])
    rasters = sorted(run_dir.glob("*.tif")) if run_dir.is_dir() else []
    run_json = run_dir / "run.json" if (run_dir / "run.json").is_file() else None

    gpkg = dest.with_suffix(".gpkg")
    cells.to_file(gpkg, layer="uhvi_cells", driver="GPKG")
    if not zones.empty:
        zones.to_file(gpkg, layer="priority_zones", driver="GPKG")
    if boundary is not None:
        gpd.GeoDataFrame({"name": [city.name]}, geometry=[wkb.loads(bytes(boundary))], crs=4326).to_file(
            gpkg, layer="city_boundary", driver="GPKG")
    if greens:
        gpd.GeoDataFrame([{k: g[k] for k in ("name", "green_space_type", "area_m2", "source")} for g in greens],
                         geometry=[wkb.loads(bytes(g["g"])) for g in greens], crs=4326).to_file(
            gpkg, layer="green_spaces", driver="GPKG")

    weights = uhvi.validate_weights(first["weights"])
    meta = {
        "city": {"id": city.id, "name": city.name, "code": city.city_code},
        "exported_at": datetime.now(UTC).isoformat(),
        "run": {"model_version": first["model_version"], "weights": weights,
                "classification_method": first["classification_method"], "class_breaks": first["class_breaks"],
                "analysis_date": first["analysis_date"].astimezone(UTC).isoformat(),
                "analysis_job_id": first["analysis_job_id"], "is_sample": bool(first["is_sample"])},
        "cells": len(cells), "scored_cells": int(cells["final_uhvi"].notna().sum()),
        "priority_zones": len(zones), "green_spaces": len(greens),
        "rasters": [p.name for p in rasters],
        "data_sources": [dict(s) for s in sources],
        "caveats": ["LST is land surface temperature, not air temperature.",
                    "UHVI is relative within the city, unvalidated, and not comparable between cities.",
                    "Planner measures are typical options; no effect is estimated."],
    }
    if first["is_sample"]:
        meta["caveats"].insert(0, "SAMPLE (synthetic) data – not measurements.")
    readme = README.format(
        city=city.name, code=city.city_code, now=datetime.now(UTC).strftime("%Y-%m-%d %H:%M"),
        model=first["model_version"], weights=" ".join(f"{k}={v}" for k, v in weights.items() if v),
        method=first["classification_method"], run_date=meta["run"]["analysis_date"][:16].replace("T", " "),
        sample="\n*** SAMPLE (synthetic) DATA – not measurements ***" if first["is_sample"] else "",
        res="grid", no_rasters="" if rasters else "  (not available for this run)",
        no_runjson="" if run_json else "  (not available for this run)",
        sources="\n".join(f"* {s['provider']} – {s['dataset_name']} ({s['license']})"
                          + (f"\n  {s['documentation_url']}" if s["documentation_url"] else "") for s in sources))

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", readme)
        z.writestr("metadata.json", json.dumps(meta, indent=2, default=str))
        z.write(gpkg, "geoheat.gpkg")
        z.writestr("cells.csv", cells_csv(cells))
        z.writestr("zones.csv", _csv(planner.zones_summary_table(planner.priority_zones(db, city_id, limit=100)),
                                     ["rank", "cells", "area_km2", "population", "priority_score", "mean_uhvi",
                                      "mean_lst_c", "mean_ndvi", "mean_builtup_pct", "driver", "lat", "lon", "measures"]))
        z.writestr("temperature_per_scene.csv", _csv(temps, tcols))
        z.writestr("vegetation_per_scene.csv", _csv(vegs, vcols))
        for p in rasters:
            z.write(p, f"rasters/{p.name}")
        if run_json:
            z.write(run_json, "run.json")
    gpkg.unlink(missing_ok=True)
    return meta
