"""Climate Action Planner (Stage 9): priority zones from the latest UHVI run.

A *priority zone* is a contiguous group (cells sharing an edge) of the city's
most vulnerable cells: by default the **top 10 % by UHVI**, which keeps zones at
neighbourhood scale and does not depend on the class-break method. (Grouping all
High / Very High cells can merge a whole inner city into one zone; that remains
available with ``top_percent=None``.) Zones are ranked by **vulnerability-weighted residents** – Σ people × UHVI/100
over the zone's cells – so a large, dense, very exposed area ranks above a small
or empty one. Each zone gets the component that drives it (largest summed w·score)
and a short list of *typical measures* for that driver.

The measures are standard heat-adaptation categories from public guidance (WHO
heat–health action planning; US EPA heat island reduction strategies). They are
options to examine, not computed effects: GeoHeat does not model how much any
measure would cool a place, what it costs, or whether it fits locally.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import numpy as np
from shapely import STRtree, wkb
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.ops import unary_union
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.gis import uhvi
from app.services.geo import geodesic_area_km2
from app.services.places import ensure_city

HIGH_CLASSES = ("High", "Very High")
REFERENCES = {
    "who": "WHO Regional Office for Europe – Heat–Health Action Plans: guidance (2008, updated 2021)",
    "epa": "US EPA – Reducing Urban Heat Islands: Compendium of Strategies",
}

#: Typical measures per main driver. Text only – no effect sizes are claimed.
MEASURES: dict[str, list[dict[str, str]]] = {
    "H": [
        {"title": "Cool and reflective surfaces", "detail": "High-albedo roofs and pavements on the hottest buildings and open spaces.", "ref": "epa"},
        {"title": "Shade where people are", "detail": "Trees, canopies or awnings on streets, squares, stops and markets.", "ref": "epa"},
        {"title": "Protect outdoor workers", "detail": "Check heat exposure of outdoor work and trading; adjust hours during heat alerts.", "ref": "who"},
    ],
    "G": [
        {"title": "Street trees and pocket parks", "detail": "Plant and irrigate trees along streets; convert leftover plots into small green spaces.", "ref": "epa"},
        {"title": "Green roofs and façades", "detail": "Vegetate suitable roofs and walls where ground space is lacking.", "ref": "epa"},
        {"title": "Keep existing green", "detail": "Protect remaining trees and green areas from sealing in planning decisions.", "ref": "epa"},
    ],
    "B": [
        {"title": "Unseal surfaces", "detail": "Replace sealed yards, car parks and squares with permeable or planted surfaces.", "ref": "epa"},
        {"title": "Water-sensitive design", "detail": "Retain rainwater locally to irrigate greenery and support evaporative cooling.", "ref": "epa"},
        {"title": "Air flow in planning", "detail": "Keep ventilation paths open when densifying.", "ref": "epa"},
    ],
    "P": [
        {"title": "Cooling places nearby", "detail": "Open cool public buildings (libraries, community centres) within walking distance during heat waves.", "ref": "who"},
        {"title": "Heat warnings that reach people", "detail": "Link heat-health warnings to local outreach in the zone's languages and channels.", "ref": "who"},
        {"title": "Prioritise busy routes", "detail": "Put shade and drinking water first on the routes and places most people use.", "ref": "who"},
    ],
    "S": [
        {"title": "Reach vulnerable residents", "detail": "Phone checks or buddy schemes for older people living alone, infants and people with chronic illness.", "ref": "who"},
        {"title": "Health and care services ready", "detail": "Heat protocols for care homes, clinics and home-care services in the zone.", "ref": "who"},
    ],
}

_CELLS_SQL = text("""
    WITH run AS (SELECT analysis_date AS d FROM vulnerability_results WHERE city_id = :c
                 ORDER BY is_sample, analysis_date DESC LIMIT 1)
    SELECT v.id, v.final_uhvi, v.classification, v.heat_score AS "H", v.population_score AS "P",
           v.vegetation_score AS "G", v.builtup_score AS "B", v.social_score AS "S",
           v.lst_day_c, v.ndvi, v.population_count, v.builtup_pct, v.class_stability,
           v.weights, v.model_version, v.classification_method, v.analysis_date, v.is_sample,
           ST_AsBinary(v.geometry) AS geom
    FROM vulnerability_results v, run
    WHERE v.city_id = :c AND v.analysis_date = run.d
""")


def _mean(values: list[float | None], weights: list[float] | None = None) -> float | None:
    pairs = [(v, w) for v, w in zip(values, weights or [1.0] * len(values), strict=True)
             if v is not None and math.isfinite(v)]
    if not pairs:
        return None
    tw = sum(w for _, w in pairs)
    return sum(v * w for v, w in pairs) / tw if tw else None


def _r(v: float | None, nd: int = 2) -> float | None:
    return None if v is None else round(float(v), nd)


def priority_zones(db: Session, city_id: int, *, top_percent: float | None = 10.0, min_cells: int = 2,
                   limit: int = 20) -> dict[str, Any]:
    """Priority zones of the city's latest UHVI run (real first), best first.

    ``top_percent``: cells at or above this upper percentile of the run's UHVI form
    zones; ``None`` uses the High and Very High classes instead."""
    ensure_city(db, city_id)
    rows = db.execute(_CELLS_SQL, {"c": city_id}).mappings().all()
    meta: dict[str, Any] = {"zones_total": 0, "min_cells": min_cells, "high_cells": 0, "isolated_high_cells": 0,
                            "selection": f"top {top_percent:g} % of cells by UHVI" if top_percent else
                                         "cells classed High or Very High", "uhvi_threshold": None,
                            "ranking": "vulnerability-weighted residents = Σ population × UHVI / 100",
                            "references": REFERENCES,
                            "caveat": "Zones group the most vulnerable cells of a relative, unvalidated index. Measures are "
                                      "typical options to examine locally – no cooling effect, cost or feasibility is "
                                      "estimated."}
    if not rows:
        return {"type": "FeatureCollection", "features": [], "metadata": {**meta, "run": None}}
    first = rows[0]
    weights = uhvi.validate_weights(first["weights"])
    meta["run"] = {"model_version": first["model_version"], "classification_method": first["classification_method"],
                   "weights": weights, "analysis_date": first["analysis_date"].isoformat(),
                   "is_sample": bool(first["is_sample"])}
    if top_percent:
        scored = [r["final_uhvi"] for r in rows if r["final_uhvi"] is not None]
        if not scored:
            return {"type": "FeatureCollection", "features": [], "metadata": meta}
        thr = float(np.percentile(scored, 100 - top_percent))
        meta["uhvi_threshold"] = round(thr, 2)
        high = [r for r in rows if r["final_uhvi"] is not None and r["final_uhvi"] >= thr]
    else:
        high = [r for r in rows if r["classification"] in HIGH_CLASSES]
    meta["high_cells"] = len(high)
    if not high:
        return {"type": "FeatureCollection", "features": [], "metadata": meta}

    geoms = [wkb.loads(bytes(r["geom"])) for r in high]
    merged = unary_union(geoms)
    parts = [p for p in getattr(merged, "geoms", [merged]) if isinstance(p, Polygon)]
    tree = STRtree(parts)
    members: dict[int, list[int]] = defaultdict(list)
    for i, g in enumerate(geoms):
        hits = tree.query(g.representative_point(), predicate="intersects")
        if len(hits):
            members[int(hits[0])].append(i)

    zones = []
    for zi, idx in members.items():
        if len(idx) < min_cells:
            meta["isolated_high_cells"] += len(idx)
            continue
        cells = [high[i] for i in idx]
        pop = [c["population_count"] for c in cells]
        pop_w = [p if p is not None else 0.0 for p in pop]
        score = sum((p or 0.0) * (c["final_uhvi"] or 0.0) / 100 for p, c in zip(pop, cells, strict=True))
        contrib = {k: sum(weights[k] * (c[k] or 0.0) for c in cells) for k in uhvi.COMPONENTS if weights[k] > 0}
        driver = max(contrib, key=contrib.get) if contrib else None  # type: ignore[arg-type]
        geom = parts[zi]
        c = geom.representative_point()
        zones.append({
            "geometry": MultiPolygon([geom]),
            "properties": {
                "cells": len(cells), "area_km2": _r(geodesic_area_km2(MultiPolygon([geom])), 3),
                "very_high_cells": sum(1 for x in cells if x["classification"] == "Very High"),
                "population": _r(sum(p for p in pop if p is not None), 0) if any(p is not None for p in pop) else None,
                "priority_score": _r(score, 1),
                "mean_uhvi": _r(_mean([x["final_uhvi"] for x in cells]), 1),
                "mean_lst_c": _r(_mean([x["lst_day_c"] for x in cells], pop_w if sum(pop_w) else None), 1),
                "mean_ndvi": _r(_mean([x["ndvi"] for x in cells]), 3),
                "mean_builtup_pct": _r(_mean([x["builtup_pct"] for x in cells]), 1),
                "mean_class_stability": _r(_mean([x["class_stability"] for x in cells]), 2),
                "driver": driver, "driver_name": uhvi.COMPONENT_NAMES.get(driver or "", None),
                "driver_shares": {k: _r(v / sum(contrib.values()), 3) for k, v in contrib.items()} if contrib else {},
                "measures": suggest_measures(driver, contrib, cells),
                "lon": _r(c.x, 5), "lat": _r(c.y, 5),
            },
        })
    zones.sort(key=lambda z: (-(z["properties"]["priority_score"] or 0), -z["properties"]["cells"]))
    meta["zones_total"] = len(zones)
    feats = []
    for rank, z in enumerate(zones[:limit], start=1):
        z["properties"]["rank"] = rank
        feats.append({"type": "Feature", "id": rank, "geometry": mapping(z["geometry"]), "properties": z["properties"]})
    meta["population_in_zones"] = _r(sum(z["properties"]["population"] or 0 for z in zones), 0)
    meta["area_in_zones_km2"] = _r(sum(z["properties"]["area_km2"] or 0 for z in zones), 2)
    return {"type": "FeatureCollection", "features": feats, "metadata": meta}


def suggest_measures(driver: str | None, contrib: dict[str, float], cells) -> list[dict[str, str]]:
    """Measures for the main driver, plus the second driver's first measure when it is
    close (≥ 75 % of the main one), plus greening when the zone is very bare."""
    if not driver:
        return []
    out = [dict(m, driver=driver) for m in MEASURES.get(driver, [])]
    ranked = sorted(contrib.items(), key=lambda kv: -kv[1])
    if len(ranked) > 1 and ranked[1][1] >= 0.75 * ranked[0][1]:
        second = ranked[1][0]
        if MEASURES.get(second):
            out.append(dict(MEASURES[second][0], driver=second))
    ndvi = _mean([c["ndvi"] for c in cells])
    if driver != "G" and ndvi is not None and ndvi < 0.2 and not any(m["driver"] == "G" for m in out):
        out.append(dict(MEASURES["G"][0], driver="G"))
    for m in out:
        m["reference"] = REFERENCES[m.pop("ref")]
    return out


def zones_summary_table(fc: dict[str, Any]) -> list[dict[str, Any]]:
    """Flat rows for CSV/PDF tables."""
    rows = []
    for f in fc["features"]:
        p = f["properties"]
        rows.append({"rank": p["rank"], "cells": p["cells"], "area_km2": p["area_km2"], "population": p["population"],
                     "priority_score": p["priority_score"], "mean_uhvi": p["mean_uhvi"], "mean_lst_c": p["mean_lst_c"],
                     "mean_ndvi": p["mean_ndvi"], "mean_builtup_pct": p["mean_builtup_pct"],
                     "driver": p["driver_name"], "lat": p["lat"], "lon": p["lon"],
                     "measures": "; ".join(m["title"] for m in p["measures"])})
    return rows

