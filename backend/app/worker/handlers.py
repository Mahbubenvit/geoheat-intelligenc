"""Job handlers. Each takes (session, job) and returns a JSON-serialisable summary.
Raise ``JobError`` for expected failures – its message is shown to the user."""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Callable
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.gis import uhvi
from app.models import AnalysisJob

log = logging.getLogger("geoheat.worker")


class JobError(Exception):
    pass


def run_vulnerability(db: Session, job: AnalysisJob) -> dict[str, Any]:
    """Recompute the UHVI for a city with the job's weights and classification method.

    Inputs are the component scores (H, P, G, B and optional S) of the city's latest
    UHVI run – real results are preferred over sample ones. The output inherits
    ``is_sample`` from its inputs.
    """
    import numpy as np

    params = job.parameters or {}
    weights = uhvi.validate_weights(params.get("weights") or uhvi.DEFAULT_WEIGHTS)
    model_version = params.get("model_version") or "uhvi-0.3"
    method = params.get("classification_method") or "equal_interval"

    inputs = db.execute(text("""
        WITH run AS (SELECT analysis_date AS d FROM vulnerability_results WHERE city_id = :c
                     ORDER BY is_sample, analysis_date DESC LIMIT 1)
        SELECT v.analysis_area_id, v.heat_score, v.population_score, v.vegetation_score,
               v.builtup_score, v.social_score, v.is_sample, ST_AsEWKB(v.geometry) AS geom, v.analysis_date,
               v.lst_day_c, v.ndvi, v.population_count, v.builtup_pct, v.social_value
        FROM vulnerability_results v, run
        WHERE v.city_id = :c AND v.analysis_date = run.d
        ORDER BY v.id
    """), {"c": job.city_id}).mappings().all()
    if not inputs:
        raise JobError(
            "No UHVI component scores are stored for this city. Heat, vegetation, population and "
            "built-up components must be processed first: run a 'full' analysis job."
        )
    if weights["S"] > 0 and all(r["social_score"] is None for r in inputs):
        raise JobError("Weight S > 0 but this run has no social component – import a social indicator and "
                       "re-run the full analysis, or set S to 0")

    keys = {"H": "heat_score", "P": "population_score", "G": "vegetation_score", "B": "builtup_score", "S": "social_score"}
    arrays = {k: np.array([np.nan if r[c] is None else r[c] for r in inputs], dtype=np.float64) for k, c in keys.items()}
    values = uhvi.compute_uhvi_array(arrays, weights)
    breaks = uhvi.class_breaks(values[np.isfinite(values)], method)
    idx = uhvi.classify_array(values, breaks)

    rows, classes, scored = [], Counter(), []
    for i, r in enumerate(inputs):
        value = None if not np.isfinite(values[i]) else round(float(values[i]), 4)
        cls = uhvi.CLASSES[idx[i]] if value is not None else None
        classes[cls or "No data"] += 1
        if value is not None:
            scored.append(value)
        rows.append({
            "c": job.city_id, "a": r["analysis_area_id"], "j": job.id,
            "h": r["heat_score"], "p": r["population_score"], "g": r["vegetation_score"], "b": r["builtup_score"],
            "s": r["social_score"], "u": value, "cl": cls, "mv": model_version, "w": json.dumps(weights),
            "m": method, "br": json.dumps([round(b, 4) for b in breaks]), "geom": r["geom"], "smp": r["is_sample"],
            "lst": r["lst_day_c"], "ndvi": r["ndvi"], "pop": r["population_count"], "bu": r["builtup_pct"],
            "soc": r["social_value"],
        })

    db.execute(text("""
        INSERT INTO vulnerability_results
          (city_id, analysis_area_id, analysis_job_id, heat_score, population_score, vegetation_score,
           builtup_score, social_score, final_uhvi, classification, model_version, weights,
           classification_method, class_breaks, lst_day_c, ndvi, population_count, builtup_pct, social_value,
           geometry, is_sample)
        VALUES (:c, :a, :j, :h, :p, :g, :b, :s, :u, :cl, :mv, CAST(:w AS jsonb), :m, CAST(:br AS jsonb),
                :lst, :ndvi, :pop, :bu, :soc, ST_GeomFromEWKB(:geom), :smp)
    """), rows)

    return {
        "units": len(rows),
        "scored_units": len(scored),
        "nodata_units": len(rows) - len(scored),
        "mean_uhvi": round(sum(scored) / len(scored), 2) if scored else None,
        "class_counts": dict(classes),
        "weights": weights,
        "model_version": model_version,
        "classification_method": method,
        "class_breaks": [round(b, 3) for b in breaks],
        "input_run_date": inputs[0]["analysis_date"].isoformat(),
        "is_sample": any(r["is_sample"] for r in inputs),
    }


def run_sensitivity(db: Session, job: AnalysisJob) -> dict[str, Any]:
    """Monte Carlo + one-at-a-time weight sensitivity of the latest (or a given) UHVI run."""
    from app.services import analysis

    p = job.parameters or {}
    progress = _progress_writer(job.id)
    try:
        result = analysis.run_sensitivity(db, job.city_id, run_job_id=p.get("run_job_id"),
                                          draws=int(p.get("draws", 500)), concentration=float(p.get("concentration", 50)),
                                          delta=float(p.get("delta", 0.1)), seed=int(p.get("seed", 0)), progress=progress)
    except analysis.AnalysisError as exc:
        raise JobError(str(exc)) from exc
    return {**result, "progress": progress.lines[-50:]}  # type: ignore[attr-defined]


# ----------------------------------------------------------------------------- ingestion
def _progress_writer(job_id: int) -> Callable[[str], None]:
    """Append progress lines to the job's result_summary (own transaction), so the
    UI can show what a long-running ingestion is doing."""
    from app.db.session import SessionLocal

    lines: list[str] = []

    def write(message: str) -> None:
        log.info("job %s: %s", job_id, message)
        lines.append(message)
        with SessionLocal.begin() as pdb:
            pdb.execute(text("UPDATE analysis_jobs SET result_summary = CAST(:s AS jsonb) WHERE id = :j"),
                        {"s": json.dumps({"progress": lines[-50:]}), "j": job_id})
    write.lines = lines  # type: ignore[attr-defined]
    return write


def _ingest_kwargs(params: dict) -> dict[str, Any]:
    from datetime import date

    kw: dict[str, Any] = {}
    if params.get("datasets"):
        kw["datasets"] = tuple(params["datasets"])
    if params.get("start_date") and params.get("end_date"):
        kw["start"] = date.fromisoformat(params["start_date"])
        kw["end"] = date.fromisoformat(params["end_date"])
    if params.get("max_cloud") is not None:
        kw["max_cloud"] = float(params["max_cloud"])
    if params.get("max_scenes"):
        kw["max_scenes"] = int(params["max_scenes"])
    return kw


def _ingest(step: str) -> Callable[[Session, AnalysisJob], dict[str, Any]]:
    def handler(db: Session, job: AnalysisJob) -> dict[str, Any]:
        from app.gis.sources.http import SourceError
        from app.services import ingest

        params = job.parameters or {}
        progress = _progress_writer(job.id)
        sources = ingest.Sources()
        try:
            if step == "boundary":
                result = ingest.ingest_boundary(db, job.city_id, sources, progress)
            elif step == "green_spaces":
                result = ingest.ingest_green_spaces(db, job.city_id, sources, progress)
            elif step == "satellite" and params.get("scene_ids"):
                result = ingest.ingest_selected_scenes(db, job.city_id, sources, dataset=params["datasets"][0],
                                                       scene_ids=params["scene_ids"], progress=progress)
                if result["status"] == "failed":
                    raise ingest.IngestError("; ".join(result["errors"]) or "no scene could be downloaded")
            elif step == "satellite":
                result = ingest.ingest_satellite(db, job.city_id, sources, progress=progress, **_ingest_kwargs(params))
            elif step == "population":
                result = ingest.ingest_population(db, job.city_id, sources, year=params.get("population_year"),
                                                  progress=progress)
            else:
                kw = _ingest_kwargs(params)
                result = ingest.ingest_all(db, job.city_id, sources, population_year=params.get("population_year"),
                                           progress=progress, **kw)
        except (ingest.IngestError, SourceError) as exc:
            raise JobError(str(exc)) from exc
        finally:
            sources.http.close()
        return {**result, "progress": progress.lines[-50:]}  # type: ignore[attr-defined]
    return handler


def run_full(db: Session, job: AnalysisJob) -> dict[str, Any]:
    """Stage 6: stored rasters → statistics, population grid, UHVI cells and exports."""
    from app.services import analysis

    p = job.parameters or {}
    progress = _progress_writer(job.id)
    try:
        result = analysis.run_analysis(
            db, job.city_id, resolution_m=float(p.get("resolution_m", 250)), weights=p.get("weights"),
            model_version=p.get("model_version") or analysis.MODEL_VERSION,
            classification_method=p.get("classification_method") or "equal_interval",
            scene_ids=p.get("scene_ids"),
            hotspot_k=float(p.get("hotspot_k", 1.0)), ndvi_threshold=float(p.get("ndvi_threshold", 0.3)),
            job_id=job.id, progress=progress)
    except analysis.AnalysisError as exc:
        raise JobError(str(exc)) from exc
    return {**result, "progress": progress.lines[-50:]}  # type: ignore[attr-defined]


HANDLERS: dict[str, Callable[[Session, AnalysisJob], dict[str, Any]]] = {
    "vulnerability": run_vulnerability,
    "full": run_full,
    "sensitivity": run_sensitivity,
    "ingest_boundary": _ingest("boundary"),
    "ingest_green_spaces": _ingest("green_spaces"),
    "ingest_satellite": _ingest("satellite"),
    "ingest_population": _ingest("population"),
    "ingest_all": _ingest("all"),
}
