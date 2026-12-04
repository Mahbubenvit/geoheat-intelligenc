"""SYNTHETIC development data for Dresden – NOT real observations.

Purpose: give the API and the frontend (Stages 3–4, 8) something to render
before the real pipeline (Stages 5–7) has run. Every row written here has
``is_sample = true`` and every text field says SAMPLE, so it can never be
mistaken for a measurement. Values follow a simple, deterministic radial
pattern (warmer, less vegetated centre) and are not derived from any sensor.

Remove with ``python -m scripts.seed --purge-sample``.
"""

from __future__ import annotations

import json
import math

from shapely.geometry import MultiPolygon, box
from sqlalchemy import text
from sqlalchemy.engine import Connection

SAMPLE_TAG = "SAMPLE"
SAMPLE_SCENE = "SAMPLE-DRESDEN-SYNTHETIC-2025-07"
SAMPLE_AREA = "SAMPLE – Dresden centre 5×5 km grid (synthetic)"
MODEL_VERSION = "uhvi-0.1-sample"
WEIGHTS = {"H": 0.40, "P": 0.30, "G": 0.20, "B": 0.10}
GRID_N = 5
CELL_KM = 1.0

CLASS_BREAKS = [(20, "Very Low"), (40, "Low"), (60, "Moderate"), (80, "High"), (100.0001, "Very High")]


def classify(uhvi: float) -> str:
    for upper, label in CLASS_BREAKS:
        if uhvi < upper:
            return label
    raise ValueError(uhvi)


def _grid(lat0: float, lon0: float):
    """GRID_N × GRID_N cells of ~CELL_KM centred on (lat0, lon0)."""
    dlat = CELL_KM / 110.574
    dlon = CELL_KM / (111.320 * math.cos(math.radians(lat0)))
    half = GRID_N / 2
    for i in range(GRID_N):
        for j in range(GRID_N):
            x0 = lon0 + (j - half) * dlon
            y0 = lat0 + (i - half) * dlat
            r = math.hypot(i - (GRID_N - 1) / 2, j - (GRID_N - 1) / 2) / (math.sqrt(2) * (GRID_N - 1) / 2)
            yield box(x0, y0, x0 + dlon, y0 + dlat), r  # r: 0 at centre … 1 at corners


def seed_dresden(conn: Connection) -> dict[str, int]:
    city = conn.execute(
        text("SELECT id, latitude, longitude FROM cities WHERE city_code = 'DEU-DRESDEN'")
    ).one_or_none()
    if city is None:
        raise RuntimeError("Dresden not found – run the base seed first")
    purge(conn)  # idempotent: replace previous sample rows

    cells = list(_grid(city.latitude, city.longitude))
    extent = MultiPolygon([box(*MultiPolygon([c for c, _ in cells]).bounds)])

    area_id = conn.execute(
        text(
            """INSERT INTO analysis_areas (city_id, name, area_type, boundary_geometry)
               VALUES (:c, :n, 'grid', ST_GeomFromText(:g, 4326)) RETURNING id"""
        ),
        {"c": city.id, "n": SAMPLE_AREA, "g": extent.wkt},
    ).scalar_one()

    obs_id = conn.execute(
        text(
            """INSERT INTO satellite_observations
                 (city_id, satellite_name, sensor_name, product_type, scene_id, acquisition_date,
                  source_dataset, spatial_resolution, footprint, metadata, is_sample)
               VALUES (:c, 'SAMPLE', 'SAMPLE', 'LST_DAY', :s, DATE '2025-07-15',
                       'SAMPLE (synthetic – not a real observation)', 1000,
                       ST_GeomFromText(:g, 4326), CAST(:m AS jsonb), true)
               RETURNING id"""
        ),
        {"c": city.id, "s": SAMPLE_SCENE, "g": extent.wkt,
         "m": json.dumps({"synthetic": True, "generator": "scripts/sample_data.py"})},
    ).scalar_one()

    # Synthetic component scores, 0–100, from the radial pattern.
    results, lsts, ndvis, pops = [], [], [], []
    for cell, r in cells:
        heat = round(90 - 60 * r, 1)
        green_lack = round(85 - 55 * r, 1)
        builtup = round(95 - 70 * r, 1)
        pop_score = round(70 - 40 * r, 1)
        uhvi = round(
            WEIGHTS["H"] * heat + WEIGHTS["P"] * pop_score + WEIGHTS["G"] * green_lack + WEIGHTS["B"] * builtup,
            2,
        )
        results.append(
            {"c": city.id, "a": area_id, "h": heat, "p": pop_score, "g": green_lack, "b": builtup,
             "u": uhvi, "cl": classify(uhvi), "geom": MultiPolygon([cell]).wkt,
             # synthetic inputs consistent with the scores (Stage 8 dashboard)
             "lst": round(41 - 9 * r, 2), "ndvi": round(0.12 + 0.45 * r, 3),
             "pop": round(9000 - 7000 * r), "bu": builtup}
        )
        lsts.append(round(41 - 9 * r, 2))
        ndvis.append(round(0.12 + 0.45 * r, 3))
        pops.append({"c": city.id, "pop": round(9000 - 7000 * r), "geom": cell.wkt})

    conn.execute(
        text(
            """INSERT INTO vulnerability_results
                 (city_id, analysis_area_id, heat_score, population_score, vegetation_score,
                  builtup_score, final_uhvi, classification, model_version, weights,
                  lst_day_c, ndvi, population_count, builtup_pct, geometry, is_sample)
               VALUES (:c, :a, :h, :p, :g, :b, :u, :cl, :mv, CAST(:w AS jsonb),
                       :lst, :ndvi, :pop, :bu, ST_GeomFromText(:geom, 4326), true)"""
        ),
        [{**r, "mv": MODEL_VERSION, "w": json.dumps(WEIGHTS)} for r in results],
    )
    conn.execute(
        text(
            """INSERT INTO population_grids (city_id, source, year, cell_resolution_m,
                                             population_count, grid_geometry, is_sample)
               VALUES (:c, 'SAMPLE (synthetic)', 2025, 1000, :pop, ST_GeomFromText(:geom, 4326), true)"""
        ),
        pops,
    )
    sorted_lst = sorted(lsts)
    conn.execute(
        text(
            """INSERT INTO temperature_statistics
                 (city_id, observation_id, time_of_day, mean_lst, min_lst, max_lst, median_lst,
                  baseline_lst, hotspot_area_km2, valid_pixel_fraction, observation_date, geometry, is_sample)
               VALUES (:c, :o, 'day', :mean, :min, :max, :med, :base, :hot, 1.0, DATE '2025-07-15',
                       ST_GeomFromText(:g, 4326), true)"""
        ),
        {"c": city.id, "o": obs_id, "mean": round(sum(lsts) / len(lsts), 2), "min": min(lsts),
         "max": max(lsts), "med": sorted_lst[len(lsts) // 2], "base": min(lsts),
         "hot": sum(CELL_KM**2 for v in lsts if v >= 38), "g": extent.wkt},
    )
    conn.execute(
        text(
            """INSERT INTO vegetation_statistics
                 (city_id, observation_id, observation_date, mean_ndvi, vegetation_percentage,
                  low_vegetation_area_km2, valid_pixel_fraction, geometry, is_sample)
               VALUES (:c, :o, DATE '2025-07-15', :mean, :pct, :low, 1.0, ST_GeomFromText(:g, 4326), true)"""
        ),
        {"c": city.id, "o": obs_id, "mean": round(sum(ndvis) / len(ndvis), 3),
         "pct": round(100 * sum(v >= 0.3 for v in ndvis) / len(ndvis), 1),
         "low": sum(CELL_KM**2 for v in ndvis if v < 0.2), "g": extent.wkt},
    )
    return {"sample_vulnerability_cells": len(results), "sample_population_cells": len(pops)}


def purge(conn: Connection) -> int:
    """Delete every is_sample row (and the sample analysis areas)."""
    n = 0
    for table in ("vulnerability_results", "temperature_statistics", "vegetation_statistics",
                  "population_grids", "green_spaces", "satellite_observations"):
        n += conn.execute(text(f"DELETE FROM {table} WHERE is_sample")).rowcount
    n += conn.execute(
        text("DELETE FROM analysis_areas WHERE name LIKE :p"), {"p": f"{SAMPLE_TAG} –%"}
    ).rowcount
    return n
