"""Surface-temperature model: how well can daytime LST be predicted from vegetation,
built-up share and population on the analysis grid?

Training needs scikit-learn (requirements-ml.txt) and writes one JSON report per city.
Reading a report (``load_report``, used by the API) does not need it.

Accuracy is measured on whole square blocks of the city that the model never saw:
neighbouring cells are very alike, so a random cell split would overstate it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.gis import storage

BASE = ["ndvi", "builtup_pct", "population"]
LABELS = {"ndvi": "Vegetation (NDVI)", "builtup_pct": "Built-up share", "population": "Population"}
LABELS |= {f"{k}_around": f"{v}, surroundings" for k, v in list(LABELS.items())}
CHOSEN = "Random forest, with surroundings"
CELL_M = 250.0
MIN_CELLS = 200
FOLDS = 5


class ModelError(Exception):
    pass


_RUN_SQL = text("""
    SELECT c.id, c.city_code, max(v.analysis_date) AS d
    FROM vulnerability_results v JOIN cities c ON c.id = v.city_id
    WHERE c.id = :c AND NOT v.is_sample GROUP BY c.id, c.city_code
""")

_CELLS_SQL = text("""
    WITH cells AS (SELECT v.lst_day_c, v.ndvi, v.builtup_pct, v.population_count, ST_Centroid(v.geometry) AS p
                   FROM vulnerability_results v WHERE v.city_id = :c AND v.analysis_date = :d AND NOT v.is_sample),
    zone AS (SELECT (CASE WHEN avg(ST_Y(p)) >= 0 THEN 32600 ELSE 32700 END
                     + floor((avg(ST_X(p)) + 180) / 6) + 1)::int AS srid FROM cells)
    SELECT lst_day_c, ndvi, builtup_pct, population_count,
           ST_X(ST_Transform(p, zone.srid)) AS x, ST_Y(ST_Transform(p, zone.srid)) AS y
    FROM cells, zone
""")


def report_path(city_code: str) -> Path:
    return storage.dataset_dir(city_code, "ai", "lst-model") / "report.json"


def _features(data: np.ndarray, cell_m: float):
    y, base, xy = data[:, 0], data[:, 1:4], data[:, 4:6]
    # Mean of each input over the 8 surrounding cells: shade and heat spill across cell edges.
    ij = np.round((xy - xy.min(axis=0)) / cell_m).astype(int)
    lookup = {tuple(k): n for n, k in enumerate(ij)}
    around = np.full_like(base, np.nan)
    for n, (i, j) in enumerate(ij):
        near = [lookup[k] for k in ((i + a, j + b) for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b) if k in lookup]
        for col in range(base.shape[1]):
            values = base[near, col]
            if np.isfinite(values).any():
                around[n, col] = np.nanmean(values)
    x = np.hstack([base, around])
    keep = np.isfinite(y) & np.isfinite(x).all(axis=1)
    return x[keep], y[keep], xy[keep], ij[keep]


def train(db: Session, city_id: int, *, block_km: float = 2.0, cell_m: float = CELL_M,
          trees: int = 200) -> dict[str, Any]:
    """Fit and evaluate on the city's latest real run, save the report and return it.
    The database is only read."""
    try:
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.inspection import permutation_importance
        from sklearn.linear_model import LinearRegression
        from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
        from sklearn.model_selection import GroupKFold
    except ImportError as exc:
        raise ModelError("scikit-learn is not installed: pip install -r requirements-ml.txt") from exc

    run = db.execute(_RUN_SQL, {"c": city_id}).mappings().one_or_none()
    if run is None:
        raise ModelError("No real analysis results for this city – run the heat analysis first")
    rows = db.execute(_CELLS_SQL, {"c": city_id, "d": run["d"]}).all()
    data = np.array([[np.nan if v is None else float(v) for v in r] for r in rows])
    x, y, xy, ij = _features(data, cell_m)
    groups = np.unique(np.floor(xy / (block_km * 1000)), axis=0, return_inverse=True)[1].ravel()
    if len(y) < MIN_CELLS or len(np.unique(groups)) < FOLDS:
        raise ModelError(f"Too little data to test a model: {len(y)} complete cells in "
                         f"{len(np.unique(groups))} blocks (need {MIN_CELLS} cells and {FOLDS} blocks)")
    splits = list(GroupKFold(n_splits=FOLDS, shuffle=True, random_state=0).split(x, groups=groups))

    def forest():
        return RandomForestRegressor(n_estimators=trees, min_samples_leaf=5, max_features=0.5, n_jobs=-1,
                                     random_state=0)

    def predict(make, cols: int) -> np.ndarray:
        """Predict every cell from a model that did not train on its block."""
        pred = np.empty(len(y))
        for tr, te in splits:
            pred[te] = y[tr].mean() if make is None else make().fit(x[tr, :cols], y[tr]).predict(x[te, :cols])
        return pred

    n_base, n_all = len(BASE), x.shape[1]
    models, chosen = [], None
    for name, make, cols in (
        ("Guess the average (baseline)", None, n_base),
        ("Linear regression, own cell", LinearRegression, n_base),
        ("Random forest, own cell", forest, n_base),
        ("Linear regression, with surroundings", LinearRegression, n_all),
        (CHOSEN, forest, n_all),
    ):
        pred = predict(make, cols)
        models.append({"name": name, "r2": round(float(r2_score(y, pred)), 3),
                       "rmse_c": round(float(root_mean_squared_error(y, pred)), 3),
                       "mae_c": round(float(mean_absolute_error(y, pred)), 3)})
        if name == CHOSEN:
            chosen = pred

    # Importance on held-out blocks: how much worse predictions get when one input is shuffled.
    drops = np.mean([permutation_importance(forest().fit(x[tr], y[tr]), x[te], y[te], n_repeats=5,
                                            random_state=0, scoring="r2").importances_mean
                     for tr, te in splits], axis=0)
    names = BASE + [f"{k}_around" for k in BASE]
    importance = sorted(({"feature": k, "label": LABELS[k], "r2_drop": round(float(d), 4)}
                         for k, d in zip(names, drops, strict=True)), key=lambda r: -r["r2_drop"])

    report = {
        "run_date": run["d"].isoformat(), "trained_at": datetime.now(UTC).isoformat(),
        "cells_used": len(y), "cells_total": len(rows), "block_km": block_km, "folds": FOLDS,
        "cell_m": cell_m, "lst_mean_c": round(float(y.mean()), 2), "lst_sd_c": round(float(y.std()), 2),
        "chosen_model": CHOSEN, "models": models, "importance": importance,
        # [column (west→east), row (south→north), observed °C, predicted °C] per cell
        "cells": [[int(i), int(j), round(float(o), 2), round(float(p), 2)]
                  for (i, j), o, p in zip(ij, y, chosen, strict=True)],
    }
    path = report_path(run["city_code"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report))
    return report


def load_report(db: Session, city_id: int) -> dict[str, Any] | None:
    """The saved report, flagged ``outdated`` if the city has been re-analysed since."""
    run = db.execute(_RUN_SQL, {"c": city_id}).mappings().one_or_none()
    if run is None:
        return None
    path = report_path(run["city_code"])
    if not path.is_file():
        return None
    report = json.loads(path.read_text())
    return {**report, "outdated": datetime.fromisoformat(report["run_date"]) != run["d"]}
