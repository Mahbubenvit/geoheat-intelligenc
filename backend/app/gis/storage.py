"""Object storage for rasters. PostgreSQL stores only URLs and metadata.

Local development uses ``file://`` URLs under GEOHEAT_RASTER_STORAGE_URL.
S3-compatible storage (AWS S3, Cloudflare R2, MinIO, Supabase Storage) is added
with deployment in Stage 10 behind the same two functions.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.core.config import get_settings


def _root() -> Path:
    url = get_settings().raster_storage_url
    parsed = urlparse(url)
    if parsed.scheme != "file":
        raise NotImplementedError(
            f"Raster storage scheme '{parsed.scheme}://' is not enabled yet (Stage 10). "
            "Use GEOHEAT_RASTER_STORAGE_URL=file:///absolute/path for local development."
        )
    return Path(unquote(parsed.path))


def safe(part: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", part).strip("_")[:120] or "x"


def raster_path(city_code: str, dataset: str, scene_id: str, asset: str) -> Path:
    """data/rasters/<CITY>/<dataset>/<scene>/<asset>.tif"""
    p = _root() / safe(city_code) / safe(dataset) / safe(scene_id) / f"{safe(asset)}.tif"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def dataset_dir(city_code: str, dataset: str, scene_id: str) -> Path:
    """data/rasters/<CITY>/<dataset>/<scene>/ – without creating it."""
    return _root() / safe(city_code) / safe(dataset) / safe(scene_id)


def to_url(path: Path) -> str:
    return path.resolve().as_uri()


def from_url(url: str) -> Path:
    parsed = urlparse(url)
    if parsed.scheme != "file":
        raise NotImplementedError(f"Cannot open {parsed.scheme}:// rasters yet")
    return Path(unquote(parsed.path))
