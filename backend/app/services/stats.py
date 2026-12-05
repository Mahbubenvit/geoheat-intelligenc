"""City-level summaries built from stored results (used by /statistics, /compare, reports).

Every number returned carries its date and source, and a summary that is
derived from sample rows says so. Absent data is ``None`` with a note – never 0. When both real and sample rows
exist, real data is always preferred; heat prefers the finest-resolution sensor.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.errors import not_found

_CITY_SQL = text("""
    SELECT c.id, c.name, c.city_code, k.iso_code, c.population, (c.geometry IS NOT NULL) AS has_boundary
    FROM cities c JOIN countries k ON k.id = c.country_id WHERE c.id = :c
""")

_HEAT_SQL = text("""
    SELECT DISTINCT ON (t.time_of_day)
           t.time_of_day, t.observation_date, t.mean_lst, t.min_lst, t.max_lst, t.median_lst,
           t.baseline_lst, t.hotspot_area_km2, t.valid_pixel_fraction, t.is_sample,
           o.satellite_name, o.sensor_name, o.source_dataset, o.spatial_resolution
    FROM temperature_statistics t JOIN satellite_observations o ON o.id = t.observation_id
    WHERE t.city_id = :c
    ORDER BY t.time_of_day, t.is_sample, o.spatial_resolution, t.observation_date DESC, t.id DESC
""")

_VEG_SQL = text("""
    SELECT v.observation_date, v.mean_ndvi, v.vegetation_percentage, v.low_vegetation_area_km2,
           v.ndvi_vegetation_threshold, v.valid_pixel_fraction, v.is_sample,
           o.satellite_name, o.source_dataset, o.spatial_resolution
    FROM vegetation_statistics v JOIN satellite_observations o ON o.id = v.observation_id
    WHERE v.city_id = :c ORDER BY v.is_sample, v.observation_date DESC, v.id DESC LIMIT 1
""")

_POP_SQL = text("""
    WITH latest AS (
        SELECT source, year FROM population_grids WHERE city_id = :c
        ORDER BY is_sample, year DESC, source LIMIT 1
    )
    SELECT p.source, p.year, count(*) AS cells,
           count(*) FILTER (WHERE p.population_count IS NULL) AS nodata_cells,
           sum(p.population_count) AS total, bool_or(p.is_sample) AS is_sample,
           max(p.cell_resolution_m) AS resolution_m
    FROM population_grids p JOIN latest l USING (source, year)
    WHERE p.city_id = :c GROUP BY p.source, p.year
""")

# The latest UHVI run = rows sharing the most recent analysis_date for the city.
_VULN_SQL = text("""
    WITH run AS (SELECT analysis_date AS d FROM vulnerability_results WHERE city_id = :c
                 ORDER BY is_sample, analysis_date DESC LIMIT 1)
    SELECT v.model_version, v.weights, v.analysis_date, v.analysis_job_id,
           count(*) AS units, count(v.final_uhvi) AS scored_units,
           avg(v.final_uhvi) AS mean_uhvi, bool_or(v.is_sample) AS is_sample
    FROM vulnerability_results v, run
    WHERE v.city_id = :c AND v.analysis_date = run.d
    GROUP BY v.model_version, v.weights, v.analysis_date, v.analysis_job_id
""")

_VULN_CLASSES_SQL = text("""
    WITH run AS (SELECT analysis_date AS d FROM vulnerability_results WHERE city_id = :c
                 ORDER BY is_sample, analysis_date DESC LIMIT 1)
    SELECT coalesce(classification, 'No data') AS cls, count(*) AS n
    FROM vulnerability_results v, run WHERE v.city_id = :c AND v.analysis_date = run.d
    GROUP BY 1
""")

# Population living in High/Very High UHVI units: each population cell is
# assigned to the UHVI unit containing its representative point.
_EXPOSED_SQL = text("""
    WITH run AS (SELECT analysis_date AS d FROM vulnerability_results WHERE city_id = :c
                 ORDER BY is_sample, analysis_date DESC LIMIT 1),
         latest AS (SELECT source, year FROM population_grids WHERE city_id = :c
                    ORDER BY is_sample, year DESC, source LIMIT 1)
    SELECT sum(p.population_count) FILTER (WHERE v.classification IN ('High','Very High')) AS exposed,
           sum(p.population_count) FILTER (WHERE v.id IS NOT NULL) AS covered
    FROM population_grids p JOIN latest l USING (source, year)
    LEFT JOIN run ON true
    LEFT JOIN vulnerability_results v
           ON v.city_id = :c AND v.analysis_date = run.d
          AND ST_Intersects(v.geometry, ST_PointOnSurface(p.grid_geometry))
    WHERE p.city_id = :c
""")

_GREEN_SQL = text("""
    SELECT count(*) AS n, sum(area_m2) / 1e6 AS area_km2, bool_or(is_sample) AS is_sample,
           array_agg(DISTINCT source) AS sources
    FROM green_spaces WHERE city_id = :c
""")


def _r(v, nd=2):
    return None if v is None else round(float(v), nd)


def _uhvi_input_dates(db: Session, city_id: int, city_code: str, job_id: int | None,
                      analysis_date: datetime) -> dict[str, list[str]] | None:
    """Satellite dates behind a UHVI run, read from the run's ``run.json``. A recomputed
    run has none of its own, so follow it back to the run its component scores came from.
    Returns None when nothing was recorded (e.g. sample data)."""
    from app.services.analysis import run_directory  # imported here: pulls in the raster stack

    seen: set[int] = set()
    while True:
        path = run_directory(city_code, job_id, analysis_date) / "run.json"
        if path.is_file():
            break
        if job_id is None or job_id in seen:
            return None
        seen.add(job_id)
        source = db.execute(text("SELECT result_summary->>'input_run_date' FROM analysis_jobs WHERE id = :j"),
                            {"j": job_id}).scalar_one_or_none()
        if source is None:
            return None
        analysis_date = datetime.fromisoformat(source)
        row = db.execute(text("""SELECT analysis_job_id FROM vulnerability_results
                                 WHERE city_id = :c AND analysis_date = :d LIMIT 1"""),
                         {"c": city_id, "d": analysis_date}).one_or_none()
        if row is None:
            return None
        job_id = row.analysis_job_id
    used = json.loads(path.read_text()).get("scenes_used") or {}

    def dates(product: str) -> list[str]:
        return sorted({s["date"] for s in used.get(product, [])})

    # Same preference as the pipeline: Landsat for heat, MODIS daytime only without it.
    return {"heat": dates("LST") or dates("LST_DAY"), "vegetation": dates("SURFACE_REFLECTANCE")}


def city_statistics(db: Session, city_id: int) -> dict[str, Any]:
    city = db.execute(_CITY_SQL, {"c": city_id}).one_or_none()
    if city is None:
        raise not_found("City", city_id)
    notes: list[str] = []
    sample = False

    heat = None
    heat_rows = db.execute(_HEAT_SQL, {"c": city_id}).mappings().all()
    if heat_rows:
        heat = {}
        for r in heat_rows:
            sample |= r["is_sample"]
            anomaly = (r["mean_lst"] - r["baseline_lst"]) if r["mean_lst"] is not None and r["baseline_lst"] is not None else None
            heat[r["time_of_day"]] = {
                "observation_date": r["observation_date"].isoformat(),
                "mean_lst_c": _r(r["mean_lst"]), "min_lst_c": _r(r["min_lst"]),
                "max_lst_c": _r(r["max_lst"]), "median_lst_c": _r(r["median_lst"]),
                "anomaly_c": _r(anomaly), "hotspot_area_km2": _r(r["hotspot_area_km2"]),
                "valid_pixel_fraction": _r(r["valid_pixel_fraction"], 3),
                "source": f"{r['satellite_name']} {r['sensor_name']} – {r['source_dataset']}",
                "spatial_resolution_m": r["spatial_resolution"], "is_sample": r["is_sample"],
            }
        notes.append("LST is land surface temperature from thermal imagery, not air temperature.")
    else:
        notes.append("No land surface temperature data processed for this city yet.")

    veg = None
    v = db.execute(_VEG_SQL, {"c": city_id}).mappings().one_or_none()
    if v:
        sample |= v["is_sample"]
        veg = {
            "observation_date": v["observation_date"].isoformat(), "mean_ndvi": _r(v["mean_ndvi"], 3),
            "vegetation_percentage": _r(v["vegetation_percentage"], 1),
            "ndvi_vegetation_threshold": v["ndvi_vegetation_threshold"],
            "low_vegetation_area_km2": _r(v["low_vegetation_area_km2"]),
            "valid_pixel_fraction": _r(v["valid_pixel_fraction"], 3),
            "source": f"{v['satellite_name']} – {v['source_dataset']}", "is_sample": v["is_sample"],
        }
    else:
        notes.append("No NDVI data processed for this city yet.")

    pop = None
    p = db.execute(_POP_SQL, {"c": city_id}).mappings().one_or_none()
    if p:
        sample |= p["is_sample"]
        exposed = db.execute(_EXPOSED_SQL, {"c": city_id}).mappings().one()
        pop = {
            "source": p["source"], "year": p["year"], "grid_cells": p["cells"],
            "nodata_cells": p["nodata_cells"], "resolution_m": p["resolution_m"],
            "population_in_grid": _r(p["total"], 0),
            "population_high_or_very_high_uhvi": _r(exposed["exposed"], 0),
            "population_covered_by_uhvi": _r(exposed["covered"], 0),
            "is_sample": p["is_sample"],
        }
        if p["nodata_cells"]:
            notes.append(f"{p['nodata_cells']} population cells have no data and are excluded from totals.")
    else:
        notes.append("No gridded population data processed for this city yet.")

    vuln = None
    vr = db.execute(_VULN_SQL, {"c": city_id}).mappings().first()
    if vr:
        sample |= vr["is_sample"]
        classes = {r.cls: r.n for r in db.execute(_VULN_CLASSES_SQL, {"c": city_id})}
        vuln = {
            "model_version": vr["model_version"], "weights": vr["weights"],
            "analysis_date": vr["analysis_date"].isoformat(), "analysis_job_id": vr["analysis_job_id"],
            "units": vr["units"], "scored_units": vr["scored_units"],
            "mean_uhvi": _r(vr["mean_uhvi"]), "class_counts": classes, "is_sample": vr["is_sample"],
            "input_dates": None if vr["is_sample"] else _uhvi_input_dates(
                db, city_id, city.city_code, vr["analysis_job_id"], vr["analysis_date"]),
        }
        notes.append("UHVI weights are an initial, unvalidated model; see model_version and weights.")
    else:
        notes.append("No vulnerability index computed for this city yet.")

    green = None
    g = db.execute(_GREEN_SQL, {"c": city_id}).mappings().one()
    if g["n"]:
        sample |= bool(g["is_sample"])
        green = {"count": g["n"], "total_area_km2": _r(g["area_km2"], 3),
                 "sources": g["sources"], "is_sample": bool(g["is_sample"])}
    else:
        notes.append("No green-space polygons loaded for this city yet.")

    if not city.has_boundary:
        notes.append("Administrative boundary not yet retrieved.")
    if sample:
        notes.insert(0, "Contains SAMPLE (synthetic) data – for development only, not real measurements.")

    return {
        "city_id": city.id, "city_name": city.name, "country_iso": city.iso_code,
        "heat": heat, "vegetation": veg, "population": pop, "vulnerability": vuln,
        "green_space": green, "contains_sample_data": sample, "notes": notes,
    }


def data_availability(db: Session, city_id: int) -> dict[str, Any]:
    rows = db.execute(text("""
        SELECT product_type, is_sample, count(*) AS n, min(acquisition_date) AS first,
               max(acquisition_date) AS last
        FROM satellite_observations WHERE city_id = :c GROUP BY product_type, is_sample
        ORDER BY is_sample, product_type
    """), {"c": city_id}).mappings().all()
    counts = db.execute(text("""
        SELECT (SELECT count(*) FROM population_grids WHERE city_id = :c) AS population_cells,
               (SELECT count(*) FROM green_spaces WHERE city_id = :c) AS green_spaces,
               (SELECT count(*) FROM vulnerability_results WHERE city_id = :c) AS vulnerability_units,
               (SELECT count(*) FROM analysis_areas WHERE city_id = :c) AS analysis_areas
    """), {"c": city_id}).mappings().one()
    return {
        "observations": [
            # Real and sample (synthetic) observations are reported separately – never mixed.
            {"product_type": r["product_type"], "count": r["n"], "first_date": r["first"].isoformat(),
             "last_date": r["last"].isoformat(), "sample_only": r["is_sample"]}
            for r in rows
        ],
        **dict(counts),
    }
