"""Year-round satellite history: temperature and NDVI numbers for every clear enough pass.

Kept in one JSON file per city, apart from the database, so the maps, the vulnerability
index, the headline statistics and the AI model never see these passes. Images are
clipped into a temporary folder, measured and deleted.
"""

from __future__ import annotations

import fcntl
import json
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from rasterio.errors import RasterioError
from sqlalchemy.orm import Session

from app.gis import pipeline as pl
from app.gis import storage
from app.gis.grid import AnalysisGrid
from app.gis.raster import clip_to_cog
from app.gis.sources import stac
from app.gis.sources.http import SourceError
from app.services import ingest

DATASETS = ("landsat", "sentinel2")
MAX_CLOUD = 60.0          # whole-scene cloud cover; clouds are also masked pixel by pixel
MIN_VALID = 0.5           # below this share of usable city pixels a mean is not representative
NDVI_THRESHOLD = 0.3


def history_path(city_code: str) -> Path:
    return storage.dataset_dir(city_code, "history", "passes") / "passes.json"


def read(city_code: str) -> list[dict[str, Any]]:
    path = history_path(city_code)
    return json.loads(path.read_text()) if path.is_file() else []


def _save(city_code: str, records: list[dict[str, Any]]) -> None:
    path = history_path(city_code)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sorted(records, key=lambda r: (r["date"], r["scene_id"]))))
    tmp.replace(path)      # never leaves a half-written file behind


@contextmanager
def _only_writer(city_code: str):
    """The daily check and a manual run must not overwrite each other's passes."""
    path = history_path(city_code).with_name("lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ingest.IngestError(f"The history of {city_code} is already being updated; try again later") from exc
        yield


def _months(start: date, end: date):
    """Search month by month, so a long period is never cut off by the search limit."""
    while start <= end:
        following = date(start.year + start.month // 12, start.month % 12 + 1, 1)
        yield start, min(end, following - timedelta(days=1))
        start = following


def _measure(sources: ingest.Sources, spec: stac.DatasetSpec, scene: stac.Scene, boundary, grid) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        bands = {}
        for a in spec.assets:
            r = clip_to_cog(sources.sign(scene.assets[a.key]["href"]), boundary, Path(tmp) / f"{a.key}.tif",
                            categorical=a.categorical)
            bands[a.key] = {"url": storage.to_url(r.path), "scale": a.scale, "offset": a.offset}
        if spec.name == "landsat":
            s = pl.landsat_lst(bands, boundary, grid).stats
            values = {"kind": "temperature", "mean_lst_c": s["mean"], "min_lst_c": s["min"], "max_lst_c": s["max"]}
        else:
            s = pl.sentinel2_ndvi(bands, boundary, grid, acquired=scene.datetime, threshold=NDVI_THRESHOLD,
                                  processing_baseline=scene.properties.get("s2:processing_baseline")).stats
            values = {"kind": "vegetation", "mean_ndvi": s["mean"], "vegetation_percentage": s["vegetation_percentage"],
                      "ndvi_threshold": NDVI_THRESHOLD}
    values = {k: (round(float(v), 4) if isinstance(v, float) or hasattr(v, "dtype") else v) for k, v in values.items()}
    return {**values, "valid_pixel_fraction": round(float(s["valid_pixel_fraction"]), 4)}


def backfill(db: Session, city_id: int, sources: ingest.Sources, *, start: date, end: date,
             datasets: tuple[str, ...] = DATASETS, max_cloud: float = MAX_CLOUD, limit: int | None = None,
             progress: Callable[[str], None] = lambda _: None) -> dict[str, int]:
    """Measure every pass in the period that is not recorded yet. Safe to stop and re-run:
    each pass is saved as soon as it is done, and failed ones are tried again."""
    city = ingest._city(db, city_id)
    with _only_writer(city["city_code"]):
        return _backfill(db, city, sources, start=start, end=end, datasets=datasets, max_cloud=max_cloud,
                         limit=limit, progress=progress)


def _backfill(db: Session, city, sources: ingest.Sources, *, start: date, end: date, datasets: tuple[str, ...],
              max_cloud: float, limit: int | None, progress: Callable[[str], None]) -> dict[str, int]:
    boundary = ingest._boundary(city)
    db.rollback()          # only read; don't hold a transaction open during downloads
    grid = AnalysisGrid.from_boundary(boundary, 250.0)
    records = read(city["city_code"])
    done = {r["scene_id"] for r in records}
    counts = {"added": 0, "too_cloudy": 0, "failed": 0, "already_done": 0}

    todo: list[tuple[stac.DatasetSpec, dict[str, Any]]] = []
    for name in datasets:
        spec = stac.DATASETS[name]
        for first, last in _months(start, end):
            for p in stac.list_passes(sources.stac, spec, boundary, start=first, end=last):
                if p["id"] in done:
                    counts["already_done"] += 1
                elif p["usable"] and p["cloud_cover"] is not None and p["cloud_cover"] <= max_cloud:
                    todo.append((spec, p))
    todo.sort(key=lambda t: t[1]["date"], reverse=True)
    todo = todo[:limit]
    progress(f"{len(todo)} passes to measure, {counts['already_done']} already recorded")

    for n, (spec, p) in enumerate(todo, 1):
        label = f"[{n}/{len(todo)}] {p['date']} {p['platform']}"
        try:
            items = sources.stac.get_items(spec.collection, [p["id"]])
            if not items:
                raise SourceError(f"{p['id']} not found")
            values = _measure(sources, spec, stac.to_scene(items[0], boundary), boundary, grid)
        except (SourceError, RasterioError, OSError, ValueError) as exc:
            counts["failed"] += 1
            progress(f"{label}: failed – {exc}")
            continue
        ok = values["valid_pixel_fraction"] >= MIN_VALID
        counts["added" if ok else "too_cloudy"] += 1
        records.append({"scene_id": p["id"], "date": p["date"], "satellite": p["platform"], "sensor": spec.sensor,
                        "resolution_m": spec.resolution_m, "cloud_cover": p["cloud_cover"], "usable": ok, **values})
        _save(city["city_code"], records)
        value = values.get("mean_lst_c", values.get("mean_ndvi"))
        progress(f"{label}: " + (f"{value:.2f} " + ("°C" if "mean_lst_c" in values else "NDVI") if ok
                                  else f"too cloudy ({values['valid_pixel_fraction']:.0%} usable)"))
    return counts
