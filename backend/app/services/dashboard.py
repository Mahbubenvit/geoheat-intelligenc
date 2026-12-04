"""Chart-ready summaries of a city's latest UHVI run (Stage 8 dashboard).

Everything is computed from stored rows – nothing is estimated or filled in:
cells without a value are left out of distributions and counted as ``nodata``.
Real results are preferred over sample ones, exactly like the map endpoints.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.gis import uhvi
from app.services.places import ensure_city

SCATTER_MAX_POINTS = 1500
HOTSPOT_ROWS = 10

_RUN_SQL = text("""
    WITH run AS (SELECT analysis_date AS d FROM vulnerability_results WHERE city_id = :c
                 ORDER BY is_sample, analysis_date DESC LIMIT 1)
    SELECT v.id, v.heat_score AS "H", v.population_score AS "P", v.vegetation_score AS "G",
           v.builtup_score AS "B", v.social_score AS "S", v.final_uhvi, v.classification, v.class_stability,
           v.lst_day_c, v.ndvi, v.population_count, v.builtup_pct, v.social_value,
           v.weights, v.model_version, v.classification_method, v.class_breaks, v.analysis_date,
           v.analysis_job_id, v.is_sample,
           ST_X(ST_PointOnSurface(v.geometry)) AS lon, ST_Y(ST_PointOnSurface(v.geometry)) AS lat,
           ST_Area(v.geometry::geography) / 1e6 AS area_km2
    FROM vulnerability_results v, run
    WHERE v.city_id = :c AND v.analysis_date = run.d ORDER BY v.id
""")

_TEMP_SQL = text("""
    WITH pref AS (SELECT bool_or(NOT is_sample) AS has_real FROM temperature_statistics WHERE city_id = :c)
    SELECT t.observation_date, t.time_of_day, t.mean_lst, t.min_lst, t.max_lst, t.median_lst, t.baseline_lst,
           t.hotspot_area_km2, t.valid_pixel_fraction, t.is_sample, o.satellite_name, o.product_type,
           o.spatial_resolution
    FROM temperature_statistics t JOIN satellite_observations o ON o.id = t.observation_id, pref
    WHERE t.city_id = :c AND t.is_sample = NOT coalesce(pref.has_real, false)
    ORDER BY t.observation_date, t.time_of_day
""")

_VEG_SQL = text("""
    WITH pref AS (SELECT bool_or(NOT is_sample) AS has_real FROM vegetation_statistics WHERE city_id = :c)
    SELECT v.observation_date, v.mean_ndvi, v.vegetation_percentage, v.low_vegetation_area_km2,
           v.valid_pixel_fraction, v.is_sample, o.satellite_name
    FROM vegetation_statistics v JOIN satellite_observations o ON o.id = v.observation_id, pref
    WHERE v.city_id = :c AND v.is_sample = NOT coalesce(pref.has_real, false)
    ORDER BY v.observation_date
""")


def platform_label(name: str | None) -> str | None:
    """'landsat-9' → 'Landsat 9', 'sentinel-2c' → 'Sentinel-2C'."""
    if not name:
        return name
    n = name.strip()
    low = n.lower()
    if low.startswith("landsat-"):
        return "Landsat " + n[8:]
    if low.startswith("sentinel-"):
        return "Sentinel-" + n[9:].upper()
    return n


def _r(v: Any, nd: int = 2) -> float | None:
    if v is None:
        return None
    v = float(v)
    return None if not math.isfinite(v) else round(v, nd)


def _arr(rows, key: str) -> np.ndarray:
    return np.array([np.nan if r[key] is None else float(r[key]) for r in rows], dtype=np.float64)


def histogram(values: np.ndarray, step: float, *, lo: float | None = None, hi: float | None = None,
              max_bins: int = 60) -> dict[str, Any] | None:
    """Fixed-width bins aligned to multiples of ``step`` (widened if there would be too many)."""
    v = values[np.isfinite(values)]
    if v.size == 0:
        return None
    lo = math.floor((v.min() if lo is None else lo) / step) * step
    hi = math.ceil((v.max() if hi is None else hi) / step) * step
    if hi <= lo:
        hi = lo + step
    while (hi - lo) / step > max_bins:
        step *= 2
        lo = math.floor(lo / step) * step
        hi = math.ceil(hi / step) * step
    edges = np.arange(lo, hi + step / 2, step)
    counts, _ = np.histogram(v, bins=edges)
    return {"step": step, "n": int(v.size), "nodata": int(values.size - v.size),
            "bins": [{"x0": _r(a, 4), "x1": _r(b, 4), "count": int(c)}
                     for a, b, c in zip(edges[:-1], edges[1:], counts, strict=True)]}


def regression(x: np.ndarray, y: np.ndarray) -> dict[str, Any] | None:
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 10 or np.ptp(x[ok]) == 0:
        return None
    slope, intercept = np.polyfit(x[ok], y[ok], 1)
    r = float(np.corrcoef(x[ok], y[ok])[0, 1])
    return {"slope": _r(slope, 4), "intercept": _r(intercept, 4), "r": _r(r, 3), "r2": _r(r * r, 3), "n": int(ok.sum())}


def city_dashboard(db: Session, city_id: int) -> dict[str, Any]:
    ensure_city(db, city_id)
    rows = db.execute(_RUN_SQL, {"c": city_id}).mappings().all()
    temps = db.execute(_TEMP_SQL, {"c": city_id}).mappings().all()
    vegs = db.execute(_VEG_SQL, {"c": city_id}).mappings().all()
    out: dict[str, Any] = {
        "city_id": city_id,
        "timeseries": {
            "temperature": [{
                "date": t["observation_date"].isoformat(), "time_of_day": t["time_of_day"],
                "sensor": "MODIS" if t["product_type"] in ("LST_DAY", "LST_NIGHT") else (platform_label(t["satellite_name"]) or "Landsat"),
                "resolution_m": t["spatial_resolution"], "mean_c": _r(t["mean_lst"]), "min_c": _r(t["min_lst"]),
                "max_c": _r(t["max_lst"]), "median_c": _r(t["median_lst"]), "baseline_c": _r(t["baseline_lst"]),
                "hotspot_area_km2": _r(t["hotspot_area_km2"]), "valid_pixel_fraction": _r(t["valid_pixel_fraction"], 3),
                "is_sample": t["is_sample"]} for t in temps],
            "vegetation": [{
                "date": v["observation_date"].isoformat(), "sensor": platform_label(v["satellite_name"]),
                "mean_ndvi": _r(v["mean_ndvi"], 3), "vegetation_percentage": _r(v["vegetation_percentage"], 1),
                "low_vegetation_area_km2": _r(v["low_vegetation_area_km2"]),
                "valid_pixel_fraction": _r(v["valid_pixel_fraction"], 3), "is_sample": v["is_sample"]} for v in vegs],
        },
        "run": None,
        "notes": [],
    }
    if not rows:
        out["notes"].append("No vulnerability index computed for this city yet.")
        return out

    first = rows[0]
    weights = uhvi.validate_weights(first["weights"])
    breaks = list(first["class_breaks"] or uhvi.EQUAL_INTERVAL_BREAKS)
    lst, ndvi = _arr(rows, "lst_day_c"), _arr(rows, "ndvi")
    pop, bu = _arr(rows, "population_count"), _arr(rows, "builtup_pct")
    u = _arr(rows, "final_uhvi")
    area = _arr(rows, "area_km2")
    classes = [r["classification"] or "No data" for r in rows]
    out["run"] = {
        "model_version": first["model_version"], "weights": weights,
        "classification_method": first["classification_method"], "class_breaks": breaks,
        "analysis_date": first["analysis_date"].isoformat(), "analysis_job_id": first["analysis_job_id"],
        "units": len(rows), "scored_units": int(np.isfinite(u).sum()), "is_sample": bool(first["is_sample"]),
        "has_inputs": bool(np.isfinite(lst).any() or np.isfinite(ndvi).any() or np.isfinite(pop).any()),
        "sensitivity_tested": any(r["class_stability"] is not None for r in rows),
    }
    if not out["run"]["has_inputs"]:
        out["notes"].append("This run stores scores only (older or sample run) – re-run the analysis for "
                            "temperature, NDVI and population charts.")

    # --- distributions --------------------------------------------------------------------
    out["histograms"] = {
        "lst_day_c": histogram(lst, 1.0),
        "ndvi": histogram(ndvi, 0.05, lo=max(-1.0, np.nanmin(ndvi)) if np.isfinite(ndvi).any() else None),
        "uhvi": histogram(u, 2.5, lo=0, hi=100),
    }
    if out["histograms"]["uhvi"]:
        b = np.asarray(breaks, dtype=np.float64)
        for bin_ in out["histograms"]["uhvi"]["bins"]:
            mid = (bin_["x0"] + bin_["x1"]) / 2
            bin_["class"] = uhvi.CLASSES[int(np.searchsorted(b, mid, side="right"))]

    # --- relationships ------------------------------------------------------------------------
    ok = np.isfinite(lst) & np.isfinite(ndvi)
    idx = np.flatnonzero(ok)
    if idx.size > SCATTER_MAX_POINTS:                 # deterministic, evenly spread sample
        idx = idx[np.linspace(0, idx.size - 1, SCATTER_MAX_POINTS).round().astype(int)]
    reg = regression(ndvi, lst)
    out["lst_vs_ndvi"] = {
        "points": [{"ndvi": _r(ndvi[i], 3), "lst": _r(lst[i], 2), "builtup_pct": _r(bu[i], 1),
                    "class": classes[i]} for i in idx],
        "sampled": bool(ok.sum() > SCATTER_MAX_POINTS), "total_points": int(ok.sum()),
        "regression": reg,
        # Interpretable effect size: change in LST for +0.1 NDVI (a cell becoming noticeably greener).
        "lst_change_per_0_1_ndvi": _r(reg["slope"] * 0.1, 2) if reg else None,
    }
    bins = []
    for lo_ in range(0, 100, 10):
        m = np.isfinite(bu) & np.isfinite(lst) & (bu >= lo_) & ((bu < lo_ + 10) if lo_ < 90 else (bu <= 100))
        bins.append({"x0": lo_, "x1": lo_ + 10, "n": int(m.sum()),
                     "mean_lst_c": _r(lst[m].mean()) if m.any() else None,
                     "p25_lst_c": _r(np.percentile(lst[m], 25)) if m.sum() >= 5 else None,
                     "p75_lst_c": _r(np.percentile(lst[m], 75)) if m.sum() >= 5 else None})
    out["lst_by_builtup"] = bins

    # --- exposure & composition by class ----------------------------------------------------------
    total_pop = float(np.nansum(pop))
    by_class = []
    active = [k for k in uhvi.COMPONENTS if weights[k] > 0]
    for cls in (*uhvi.CLASSES, "No data"):
        m = np.array([c == cls for c in classes])
        if not m.any() and cls == "No data":
            continue
        p = float(np.nansum(pop[m])) if m.any() else 0.0
        contrib = {}
        for k in active:
            s = _arr([rows[i] for i in np.flatnonzero(m)], k) if m.any() else np.array([])
            contrib[k] = _r(weights[k] * np.nanmean(s), 2) if s.size and np.isfinite(s).any() else None
        by_class.append({
            "class": cls, "cells": int(m.sum()), "area_km2": _r(np.nansum(area[m]), 2),
            "population": _r(p, 0) if np.isfinite(pop[m]).any() else None,
            "population_share": _r(p / total_pop, 4) if total_pop > 0 and np.isfinite(pop[m]).any() else None,
            "mean_lst_c": _r(np.nanmean(lst[m])) if np.isfinite(lst[m]).any() else None,
            "mean_ndvi": _r(np.nanmean(ndvi[m]), 3) if np.isfinite(ndvi[m]).any() else None,
            "contribution": contrib if cls != "No data" else None,
        })
    out["by_class"] = by_class
    out["population_total"] = _r(total_pop, 0) if np.isfinite(pop).any() else None

    # --- drivers & hotspots ----------------------------------------------------------------------
    drivers: Counter = Counter()
    dominant = []
    for r in rows:
        d = uhvi.dominant_component({k: r[k] for k in uhvi.COMPONENTS}, weights) if r["final_uhvi"] is not None else None
        dominant.append(d)
        if d:
            drivers[d] += 1
    out["drivers"] = [{"component": k, "name": uhvi.COMPONENT_NAMES[k], "cells": drivers.get(k, 0)}
                      for k in active]
    top = sorted((i for i in range(len(rows)) if np.isfinite(u[i])), key=lambda i: (-u[i], rows[i]["id"]))
    out["hotspots"] = [{
        "id": rows[i]["id"], "lon": _r(rows[i]["lon"], 5), "lat": _r(rows[i]["lat"], 5), "uhvi": _r(u[i], 1),
        "class": classes[i], "lst_day_c": _r(lst[i], 1), "ndvi": _r(ndvi[i], 2), "population": _r(pop[i], 0),
        "builtup_pct": _r(bu[i], 0), "driver": dominant[i], "class_stability": _r(rows[i]["class_stability"], 2),
    } for i in top[:HOTSPOT_ROWS]]
    if out["run"]["is_sample"]:
        out["notes"].insert(0, "SAMPLE (synthetic) data – for development only, not real measurements.")
    out["notes"].append("LST is land surface temperature (satellite, ~10:30 local time), not air temperature.")
    out["notes"].append("UHVI scores are relative within this city; they are not comparable between cities.")
    return out
